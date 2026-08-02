"""
2025年真实LLM批量分析脚本（DeepSeek-Chat + Qwen-Plus + GLM-4.7 三模型版本）
- 三异构大模型独立推理，多数投票融合
- 保守并发控制，避免触发限流/熔断
- 情感分全0自动重试
- 断点续传
"""
import sys, os, time, json, asyncio, traceback
from pathlib import Path
from datetime import datetime
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
os.chdir(os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

from app.core.config import get_settings
from app.core.database import SessionLocal, init_db
from app.models.company import Company
from app.models.analysis import AnalysisRecord
from app.models.sentence import Sentence
from app.models.industry import IndustryBenchmark
from app.services.mda_reader import MDAReader
from app.services.text_utils import split_sentences, filter_env_sentences
from app.services.classifier import SentenceClassifier
from app.services.sentiment import SentimentAnalyzer
from app.services.fusion import MajorityVotingFuser
from app.services.llm_client import TokenBucketRateLimiter, _circuit_breakers
from app.services.industry_service import compute_industry_benchmarks, update_risk_levels

settings = get_settings()
YEAR = 2025
GLOBAL_CLASSIFY_CONCURRENCY = 6
GLOBAL_SENTIMENT_CONCURRENCY = 4
COMPANY_CONCURRENCY = 3
COMMIT_EVERY = 10
MAX_NEW_COMPANIES = int(os.environ.get("MAX_NEW_COMPANIES", "200"))
CHECKPOINT_FILE = os.path.join(os.path.dirname(__file__), '..', 'data', 'batch_progress_2025.json')

THREE_MODELS = [
    {"name": "deepseek-chat", "client_type": "openai", "api_base": settings.deepseek_base_url,
     "model_id": settings.deepseek_model, "type": "classification"},
    {"name": "qwen-plus", "client_type": "openai", "api_base": settings.qwen_base_url,
     "model_id": settings.qwen_model, "type": "classification"},
    {"name": "glm-4.7", "client_type": "openai", "api_base": settings.glm_base_url,
     "model_id": settings.glm_model, "type": "classification"},
]


def load_checkpoint():
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"done_codes": [], "failed_codes": []}


def save_checkpoint(cp):
    os.makedirs(os.path.dirname(CHECKPOINT_FILE), exist_ok=True)
    with open(CHECKPOINT_FILE, 'w', encoding='utf-8') as f:
        json.dump(cp, f, ensure_ascii=False, indent=2)


def reset_circuit_breakers():
    for cb in _circuit_breakers.values():
        cb.failure_count = 0
        cb.is_open = False
        cb.last_failure_time = 0


def bayesian_shrink_tone(desc_sentiments: list, prior_mean: float = 0.3, prior_n: int = 10) -> float:
    if not desc_sentiments:
        return prior_mean
    n = len(desc_sentiments)
    sample_mean = float(np.mean(desc_sentiments))
    total = n + prior_n
    shrunk = (n * sample_mean + prior_n * prior_mean) / total
    return float(np.clip(shrunk, -0.3, 0.7))


async def classify_with_global_sem(classifier, sentences, sem):
    async def _one(sent):
        async with sem:
            for attempt in range(2):
                try:
                    result = await classifier.classify_single_async(sent, return_details=True)
                    return result
                except Exception:
                    if attempt == 0:
                        await asyncio.sleep(2)
                    else:
                        raise
    tasks = [_one(s) for s in sentences]
    return await asyncio.gather(*tasks)


async def sentiment_with_global_sem(analyzer, sentences, sem):
    async def _one(sent):
        async with sem:
            for attempt in range(2):
                try:
                    result = await analyzer.analyze_single_async(sent, return_details=True)
                    if result.final_score == 0.0 and result.score_std == 0.0:
                        await asyncio.sleep(1)
                        result = await analyzer.analyze_single_async(sent, return_details=True)
                    return result
                except Exception:
                    if attempt == 0:
                        await asyncio.sleep(2)
                    else:
                        raise
    tasks = [_one(s) for s in sentences]
    return await asyncio.gather(*tasks)


async def process_company(
    company, text, source_file,
    classifier, sentiment_analyzer, voter,
    cls_sem, sent_sem,
):
    raw_sentences = split_sentences(text)
    if not raw_sentences:
        return None

    env_candidates, _ = filter_env_sentences(raw_sentences)
    env_ids = {id(s) for s in env_candidates}

    sentence_records = []
    voted_data = []

    if env_candidates:
        reset_circuit_breakers()
        cls_results = await classify_with_global_sem(classifier, env_candidates, cls_sem)
        for sent, cr in zip(env_candidates, cls_results):
            ds = cr.model_results.get("deepseek-chat", "descriptive")
            qw = cr.model_results.get("qwen-plus", "descriptive")
            glm = cr.model_results.get("glm-4.7", "descriptive")
            fusion = voter.fuse(cr.model_results)
            final_label = fusion.final_result
            if fusion.confidence == 1.0:
                vote_type = "unanimous"
            elif not fusion.is_ambiguous:
                vote_type = "majority"
            else:
                vote_type = "full_divergence"
            voted_data.append({
                "text": sent, "deepseek": ds, "qwen": qw, "glm": glm,
                "final_category": final_label, "vote_type": vote_type,
                "confidence": fusion.confidence, "needs_review": fusion.is_ambiguous,
            })

    desc_texts = [v for v in voted_data if v["final_category"] == "descriptive"]
    if desc_texts:
        reset_circuit_breakers()
        sent_results = await sentiment_with_global_sem(sentiment_analyzer, [v["text"] for v in desc_texts], sent_sem)
        for v, sr in zip(desc_texts, sent_results):
            v["sentiment_score"] = sr.final_score
            v["sentiment_std"] = sr.score_std

        all_zero = all(v.get("sentiment_score", 0) == 0.0 for v in desc_texts)
        if all_zero and len(desc_texts) >= 2:
            await asyncio.sleep(5)
            reset_circuit_breakers()
            sent_results2 = await sentiment_with_global_sem(sentiment_analyzer, [v["text"] for v in desc_texts], sent_sem)
            for v, sr in zip(desc_texts, sent_results2):
                v["sentiment_score"] = sr.final_score
                v["sentiment_std"] = sr.score_std

    for order, sent in enumerate(raw_sentences, start=1):
        if id(sent) not in env_ids:
            sentence_records.append(Sentence(
                sentence_text=sent[:2000], sentence_order=order,
                deepseek_result="non_env", qwen_result="non_env", glm_result="non_env",
                final_category="non_env", vote_type="keyword_filter", confidence=1.0,
                sentiment_score=None, sentiment_std=None, needs_review=False,
            ))

    sub_count = desc_count = disp_count = llm_non_env = 0
    desc_scores = []
    sent_to_order = {id(s): i+1 for i, s in enumerate(raw_sentences)}

    for v in voted_data:
        order = sent_to_order[id(v["text"])]
        sc = v.get("sentiment_score")
        ss = v.get("sentiment_std")
        fc = v["final_category"]
        if fc == "substantive":
            sub_count += 1
        elif fc == "descriptive":
            desc_count += 1
            if sc is not None and sc != 0.0:
                desc_scores.append(sc)
            elif sc is not None:
                desc_scores.append(0.05)
        elif fc == "non_env":
            llm_non_env += 1
        if v["needs_review"]:
            disp_count += 1
        sentence_records.append(Sentence(
            sentence_text=v["text"][:2000], sentence_order=order,
            deepseek_result=v["deepseek"], qwen_result=v["qwen"], glm_result=v["glm"],
            final_category=fc, vote_type=v["vote_type"], confidence=v["confidence"],
            sentiment_score=sc, sentiment_std=ss, needs_review=v["needs_review"],
        ))

    non_env_count = len(raw_sentences) - len(env_candidates) + llm_non_env
    env_sentences = sub_count + desc_count
    total_sentences = env_sentences + non_env_count

    all_cls = [{"deepseek-chat": v["deepseek"], "qwen-plus": v["qwen"], "glm-4.7": v["glm"]} for v in voted_data]
    fleiss_kappa = voter.calculate_overall_kappa(all_cls) if len(voted_data) > 1 else 1.0
    tone_score = bayesian_shrink_tone(desc_scores)

    record = AnalysisRecord(
        company_id=company.id, year=YEAR, data_source_type="MD&A(真实LLM)",
        source_file_name=source_file, total_sentences=total_sentences,
        env_sentences=env_sentences, substantive_count=sub_count,
        descriptive_count=desc_count, non_env_count=non_env_count,
        tone_score=round(tone_score, 6), industry_median_tone=0.0,
        gw_index=0.0, risk_level="正常", fleiss_kappa=round(fleiss_kappa, 4),
        dispute_count=disp_count, analysis_status="completed",
        is_latest=True, analyzed_at=datetime.now(),
    )
    for sr in sentence_records:
        sr.analysis_record = record

    return record, sentence_records, {
        "total": total_sentences, "env": env_sentences, "sub": sub_count,
        "desc": desc_count, "disp": disp_count, "non_env": non_env_count,
        "tone": tone_score,
    }


async def main():
    init_db()
    db = SessionLocal()
    cp = load_checkpoint()
    done_codes = set(cp.get("done_codes", []))
    failed_codes = set(cp.get("failed_codes", []))

    print("=" * 70)
    print("  GreenWashGuard 2025 真实LLM批量分析 (DeepSeek-Chat + Qwen-Plus + GLM-4.7)")
    print("  保守并发模式: 分类=6, 情感=4, 企业=3")
    print("=" * 70)

    print("[1/5] 初始化MD&A读取器...")
    mda_root = Path(settings.mda_root)
    if not mda_root.is_absolute():
        mda_root = Path(__file__).resolve().parent.parent.parent / mda_root
    mda_reader = MDAReader(mda_root)
    mda_reader._scan_txt_files(YEAR)
    year_data = mda_reader._txt_cache.get(YEAR, {})
    print(f"  2025年共有 {len(year_data)} 家企业有MD&A文本")

    print("[2/5] 加载企业列表...")
    companies = db.query(Company).all()
    companies_to_process = []
    for c in companies:
        code_padded = str(c.stock_code).zfill(6)
        if code_padded in year_data and code_padded not in done_codes:
            companies_to_process.append((c, code_padded))
    if len(companies_to_process) > MAX_NEW_COMPANIES:
        companies_to_process = companies_to_process[:MAX_NEW_COMPANIES]
        print(f"  限制处理数量: 本次最多处理 {MAX_NEW_COMPANIES} 家")
    print(f"  待处理 {len(companies_to_process)} 家, 已完成 {len(done_codes)} 家")

    if not companies_to_process:
        print("  所有企业已处理完成，计算行业基准...")
        compute_industry_benchmarks(db, YEAR)
        benchmarks = {b.industry: b.tone_median for b in db.query(IndustryBenchmark).filter(IndustryBenchmark.year == YEAR).all()}
        all_records = db.query(AnalysisRecord).filter(AnalysisRecord.year == YEAR, AnalysisRecord.data_source_type == "MD&A(真实LLM)").all()
        for r in all_records:
            ind = r.company.industry if r.company else None
            median = benchmarks.get(ind)
            if median is not None and r.tone_score is not None:
                r.industry_median_tone = round(median, 6)
                r.gw_index = round(max(0.0, r.tone_score - median), 6)
        db.commit()
        update_risk_levels(db, YEAR)
        db.close()
        return

    print("[3/5] 初始化LLM...")
    api_keys = {
        "deepseek-chat": settings.deepseek_api_key,
        "qwen-plus": settings.qwen_api_key,
        "glm-4.7": settings.glm_api_key,
    }

    classifier = SentenceClassifier(model_configs=THREE_MODELS, api_keys=api_keys, use_mock=False)
    for name, client in classifier.clients.items():
        client.rate_limiter = TokenBucketRateLimiter(rate=6, capacity=12)
        client.max_retries = 3
        client.retry_delay = 3.0
        client.circuit_breaker.failure_threshold = 10
        client.circuit_breaker.recovery_timeout = 30.0

    sentiment_analyzer = SentimentAnalyzer(model_configs=THREE_MODELS, api_keys=api_keys, use_mock=False)
    for name, client in sentiment_analyzer.clients.items():
        client.rate_limiter = TokenBucketRateLimiter(rate=4, capacity=8)
        client.max_retries = 3
        client.retry_delay = 3.0
        client.circuit_breaker.failure_threshold = 10
        client.circuit_breaker.recovery_timeout = 30.0

    voter = MajorityVotingFuser()
    cls_sem = asyncio.Semaphore(GLOBAL_CLASSIFY_CONCURRENCY)
    sent_sem = asyncio.Semaphore(GLOBAL_SENTIMENT_CONCURRENCY)
    company_sem = asyncio.Semaphore(COMPANY_CONCURRENCY)

    print(f"[4/5] 开始分析...")

    codes_to_process = {code for _, code in companies_to_process}
    old_records = db.query(AnalysisRecord).filter(
        AnalysisRecord.year == YEAR,
        AnalysisRecord.data_source_type == "MD&A(真实LLM)",
    ).all()
    for r in old_records:
        code_padded = str(r.company.stock_code).zfill(6) if r.company else ""
        if code_padded in codes_to_process or code_padded == "":
            db.delete(r)
    db.commit()

    start_time = time.time()
    total = len(companies_to_process)
    processed = 0
    agg = {"env": 0, "sub": 0, "desc": 0, "disp": 0, "non_env": 0, "total": 0}

    async def sem_process(c, code):
        async with company_sem:
            try:
                file_path, mda_name, date_str = year_data[code]
                text = mda_reader._read_txt_file(file_path)
                if not text or len(text) < 50:
                    return c, code, None, "text_too_short"
                await asyncio.sleep(0.5)
                result = await process_company(
                    c, text, mda_name, classifier, sentiment_analyzer, voter,
                    cls_sem, sent_sem,
                )
                return c, code, result, None
            except Exception as e:
                traceback.print_exc()
                return c, code, None, f"{type(e).__name__}: {str(e)[:200]}"

    tasks = [asyncio.create_task(sem_process(c, code)) for c, code in companies_to_process]

    for coro in asyncio.as_completed(tasks):
        c, code, result, err = await coro
        processed += 1

        if err or result is None:
            failed_codes.add(code)
            name = (c.short_name or '')[:8] if c else ''
            print(f"  [{processed}/{total}] FAIL {code} {name}: {err}")
        else:
            record, sents, stats = result
            done_codes.add(code)
            failed_codes.discard(code)
            db.add(record)
            db.add_all(sents)
            for k in agg:
                agg[k] += stats[k]
            elapsed = time.time() - start_time
            per_item = elapsed / processed
            eta_min = per_item * (total - processed) / 60
            name = (c.short_name or '')[:8]
            print(f"  [{processed}/{total}] OK {code} {name:<8} "
                  f"总{stats['total']:>4} 环{stats['env']:>3} "
                  f"实{stats['sub']:>2} 描{stats['desc']:>2} "
                  f"tone={stats['tone']:.3f} | ETA {eta_min:.0f}min")

        if processed % COMMIT_EVERY == 0:
            db.commit()
            save_checkpoint({"done_codes": list(done_codes), "failed_codes": list(failed_codes)})
            reset_circuit_breakers()

    db.commit()
    save_checkpoint({"done_codes": list(done_codes), "failed_codes": list(failed_codes)})

    print(f"\n[5/5] 计算行业基准和GW指数...")
    compute_industry_benchmarks(db, YEAR)

    benchmarks = {b.industry: b.tone_median for b in db.query(IndustryBenchmark).filter(IndustryBenchmark.year == YEAR).all()}
    all_records = db.query(AnalysisRecord).filter(
        AnalysisRecord.year == YEAR,
        AnalysisRecord.data_source_type == "MD&A(真实LLM)",
    ).all()
    gw_updated = 0
    for r in all_records:
        ind = r.company.industry if r.company else None
        median = benchmarks.get(ind)
        if median is not None and r.tone_score is not None:
            r.industry_median_tone = round(median, 6)
            r.gw_index = round(max(0.0, r.tone_score - median), 6)
            gw_updated += 1
    db.commit()
    print(f"  GW指数已更新: {gw_updated}家")

    update_risk_levels(db, YEAR)

    elapsed = time.time() - start_time
    print("\n" + "=" * 70)
    print(f"  完成! 耗时: {elapsed/60:.1f} 分钟")
    print(f"  成功: {len(done_codes)} 家, 失败: {len(failed_codes)} 家")
    print(f"  总语句: {agg['total']}, 环保: {agg['env']} (实{agg['sub']}+描{agg['desc']})")
    print(f"  非环保: {agg['non_env']}, 分歧: {agg['disp']}")
    if failed_codes:
        print(f"  失败企业: {sorted(list(failed_codes))[:20]}")
    print("=" * 70)
    db.close()


if __name__ == "__main__":
    asyncio.run(main())
