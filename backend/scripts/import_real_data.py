"""
批量导入本地MD&A真实数据脚本

功能:
1. 扫描 data/CMDA_管理层讨论与分析_ALL 目录下的Excel和txt文件
2. 提取所有可用企业列表
3. 根据行业映射自动匹配申万一级行业
4. 批量导入企业到数据库（is_seed=False，标记为真实数据企业）
5. 可选：批量运行分析并保存结果（mock模式）

用法:
  python scripts/import_real_data.py              # 仅导入企业列表
  python scripts/import_real_data.py --analyze    # 导入企业并批量分析
  python scripts/import_real_data.py --year 2024  # 指定年份
  python scripts/import_real_data.py --clear      # 清除之前的真实企业数据再导入
"""
import sys
import json
import argparse
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.core.database import SessionLocal, init_db
from app.models.company import Company, FINANCIAL_INDUSTRIES
from app.models.analysis import AnalysisRecord
from app.models.sentence import Sentence
from app.models.watchlist import Watchlist
from app.services.mda_reader import MDAReader
from app.core.config import get_settings
import functools
print = functools.partial(print, flush=True)

settings = get_settings()


def load_industry_map() -> dict:
    """加载股票代码到行业的映射"""
    industry_map = {}

    map_paths = [
        BASE_DIR / "data" / "industry_map.json",
        BASE_DIR / "data" / "sw_industry_map_akshare.json",
    ]

    for p in map_paths:
        if p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if "code_to_industry_sw" in data:
                    industry_map.update(data["code_to_industry_sw"])
                else:
                    industry_map.update(data)
                print(f"  加载行业映射: {p.name} ({len(data.get('code_to_industry_sw', data))} 条)")
            except Exception as e:
                print(f"  警告: 无法加载行业映射 {p}: {e}")

    return industry_map


def load_st_codes() -> set:
    """加载ST公司代码集合"""
    st_path = BASE_DIR / "data" / "st_codes_em.json"
    if st_path.exists():
        try:
            with open(st_path, "r", encoding="utf-8") as f:
                codes = json.load(f)
            return set(str(c).zfill(6) for c in codes)
        except Exception as e:
            print(f"  警告: 无法加载ST代码列表: {e}")
    return set()


def guess_industry(stock_code: str, company_name: str, industry_map: dict) -> str:
    """根据股票代码和名称猜测行业"""
    code = str(stock_code).zfill(6)

    if code in industry_map:
        return industry_map[code]

    name_keywords = {
        "银行": "银行",
        "证券": "非银金融",
        "保险": "非银金融",
        "信托": "非银金融",
        "地产": "房地产",
        "房产": "房地产",
        "医药": "医药生物",
        "生物": "医药生物",
        "医疗": "医药生物",
        "药": "医药生物",
        "科技": "计算机",
        "软件": "计算机",
        "信息": "计算机",
        "电子": "电子",
        "半导体": "电子",
        "芯片": "电子",
        "汽车": "汽车",
        "比亚迪": "汽车",
        "电池": "电力设备",
        "新能源": "电力设备",
        "光伏": "电力设备",
        "风电": "电力设备",
        "电力": "电力设备",
        "石化": "石油石化",
        "石油": "石油石化",
        "化工": "基础化工",
        "化学": "基础化工",
        "钢铁": "钢铁",
        "煤炭": "煤炭",
        "有色": "有色金属",
        "金属": "有色金属",
        "食品": "食品饮料",
        "白酒": "食品饮料",
        "酒": "食品饮料",
        "饮料": "食品饮料",
        "家电": "家用电器",
        "电器": "家用电器",
        "机械": "机械设备",
        "装备": "机械设备",
        "传媒": "传媒",
        "娱乐": "传媒",
        "通信": "通信",
        "电信": "通信",
        "运输": "交通运输",
        "物流": "交通运输",
        "航空": "交通运输",
        "港口": "交通运输",
        "铁路": "交通运输",
        "建筑": "建筑装饰",
        "建材": "建筑材料",
        "水泥": "建筑材料",
        "农业": "农林牧渔",
        "牧": "农林牧渔",
        "农": "农林牧渔",
        "纺织": "纺织服饰",
        "服装": "纺织服饰",
        "轻工": "轻工制造",
        "造纸": "轻工制造",
        "商贸": "商贸零售",
        "零售": "商贸零售",
        "超市": "商贸零售",
        "社会服务": "社会服务",
        "旅游": "社会服务",
        "酒店": "社会服务",
        "环保": "环保",
        "公用": "公用事业",
        "水务": "公用事业",
        "燃气": "公用事业",
        "国防": "国防军工",
        "军工": "国防军工",
        "航天": "国防军工",
        "航空": "国防军工",
        "计算机": "计算机",
        "互联网": "传媒",
    }

    for kw, ind in name_keywords.items():
        if kw in company_name:
            return ind

    return ""


def clear_real_companies(db):
    """清除已有的真实企业数据（非种子）及其分析记录"""
    print("清除已有真实企业数据...")
    real_companies = db.query(Company).filter(Company.is_seed == False).all()
    count = 0
    for comp in real_companies:
        db.query(Watchlist).filter(Watchlist.company_id == comp.id).delete()
        records = db.query(AnalysisRecord).filter(AnalysisRecord.company_id == comp.id).all()
        for rec in records:
            db.query(Sentence).filter(Sentence.analysis_record_id == rec.id).delete()
            db.delete(rec)
        db.delete(comp)
        count += 1
    db.commit()
    print(f"  已清除 {count} 家真实企业及其分析记录")


def import_companies(year: int = None, clear: bool = False, analyze: bool = False):
    """主导入函数"""
    print("=" * 60)
    print("GreenwashGuard - 本地真实数据导入工具")
    print("=" * 60)

    init_db()
    db = SessionLocal()

    try:
        mda_root = Path(settings.mda_root)
        if not mda_root.is_absolute():
            mda_root = BASE_DIR.parent / mda_root

        print(f"\nMD&A数据目录: {mda_root}")
        if not mda_root.exists():
            print(f"错误: 数据目录不存在!")
            return

        if clear:
            clear_real_companies(db)

        industry_map = load_industry_map()
        st_codes = load_st_codes()
        print(f"  ST公司代码数: {len(st_codes)}")

        reader = MDAReader(mda_root)

        print(f"\n扫描本地MD&A数据...")
        available = reader.get_available_companies(year=year)
        print(f"  共找到 {len(available)} 家企业")

        imported = 0
        skipped_fin = 0
        skipped_st = 0
        skipped_existing = 0
        skipped_no_industry = 0
        updated = 0

        for comp_info in available:
            code = comp_info["stock_code"]
            name = comp_info["company_name"] or ""
            data_year = comp_info["year"]

            is_st = code in st_codes or "ST" in name.upper() or "*ST" in name
            if is_st:
                skipped_st += 1
                continue

            industry = guess_industry(code, name, industry_map)
            if industry in FINANCIAL_INDUSTRIES:
                skipped_fin += 1
                continue

            existing = db.query(Company).filter(Company.stock_code == code).first()

            if existing:
                if existing.is_seed:
                    if name and not existing.company_name:
                        existing.company_name = name
                    if industry and (not existing.industry or existing.industry not in industry_map):
                        existing.industry = industry
                    if name and not existing.short_name:
                        existing.short_name = name
                    updated += 1
                else:
                    skipped_existing += 1
                continue

            if not industry:
                skipped_no_industry += 1
                industry = "其他"

            company = Company(
                stock_code=code,
                company_name=name or code,
                industry=industry,
                short_name=name or code,
                is_a_share=True,
                is_seed=False,
                is_st=is_st,
                is_active=True,
            )
            db.add(company)
            imported += 1

            if imported % 200 == 0:
                db.flush()
                print(f"  已处理 {imported}/{len(available)}...")

        db.commit()

        print(f"\n导入统计:")
        print(f"  新增导入: {imported} 家")
        print(f"  更新种子企业: {updated} 家")
        print(f"  已存在跳过: {skipped_existing} 家")
        print(f"  金融类剔除: {skipped_fin} 家")
        print(f"  ST类剔除: {skipped_st} 家")
        print(f"  行业未知(标记为其他): {skipped_no_industry} 家")

        total = db.query(Company).filter(Company.is_seed == False).count()
        print(f"\n数据库中真实企业总数: {total} 家")
        seed_total = db.query(Company).filter(Company.is_seed == True).count()
        print(f"数据库中种子企业总数: {seed_total} 家")

        if analyze:
            print(f"\n{'='*60}")
            print("开始批量分析本地真实数据...")
            print(f"{'='*60}")
            _batch_analyze(db, reader, year)

    except Exception as e:
        db.rollback()
        print(f"\n错误: {e}")
        import traceback
        traceback.print_exc()
    finally:
        db.close()


def _batch_analyze(db, reader: MDAReader, target_year: int = None):
    """批量分析真实企业数据（分析每家企业所有可用年份的MD&A文本）

    Args:
        target_year: 如果指定则只分析该年份，否则分析2012-2025所有年份
    """
    real_companies = db.query(Company).filter(
        Company.is_seed == False,
        Company.is_st == False,
        Company.is_active == True,
        Company.industry.notin_(FINANCIAL_INDUSTRIES),
    ).all()

    total_companies = len(real_companies)
    print(f"待分析企业数: {total_companies}")
    print(f"分析模式: {'指定年份 ' + str(target_year) if target_year else '所有年份(2012-2025)'}")

    from app.services.mock_service import run_mock_analysis
    from app.services.industry_service import get_industry_median
    from datetime import datetime

    total_records = 0
    errors = 0
    skipped_no_text = 0
    companies_with_data = 0

    for idx, company in enumerate(real_companies):
        try:
            if target_year:
                years_to_analyze = {target_year: reader.get_company_mda_text(
                    company.stock_code, target_year=target_year
                )}
                years_to_analyze = {
                    y: (t, n) for y, (t, y2, n) in years_to_analyze.items() if t
                }
            else:
                all_years = reader.get_company_all_years(company.stock_code)
                years_to_analyze = all_years

            if not years_to_analyze:
                skipped_no_text += 1
                continue

            companies_with_data += 1
            company_records = 0

            for mda_year, (text, mda_name) in sorted(years_to_analyze.items()):
                if not text or len(text.strip()) < 50:
                    continue

                existing = (
                    db.query(AnalysisRecord)
                    .filter(
                        AnalysisRecord.company_id == company.id,
                        AnalysisRecord.year == mda_year,
                    )
                    .first()
                )
                if existing:
                    db.query(Sentence).filter(Sentence.analysis_record_id == existing.id).delete()
                    db.delete(existing)

                db_median = get_industry_median(db, company.industry, mda_year)
                result = run_mock_analysis(text, company.industry, industry_median=db_median)

                record = AnalysisRecord(
                    company_id=company.id,
                    year=mda_year,
                    data_source_type="MD&A(本地真实)",
                    total_sentences=result["total_sentences"],
                    env_sentences=result["env_sentences"],
                    substantive_count=result["substantive_count"],
                    descriptive_count=result["descriptive_count"],
                    non_env_count=result["non_env_count"],
                    tone_score=result["tone_score"],
                    industry_median_tone=result["industry_median_tone"],
                    gw_index=result["gw_index"],
                    risk_level="正常",
                    fleiss_kappa=result["fleiss_kappa"],
                    dispute_count=result["divergence_count"],
                    analysis_status="completed",
                    is_latest=False,
                    analyzed_at=datetime.now(),
                )
                db.add(record)
                db.flush()

                for s in result["sentence_results"]:
                    sentence = Sentence(
                        analysis_record_id=record.id,
                        sentence_text=s["sentence_text"],
                        sentence_order=s["sentence_order"],
                        deepseek_result=s["deepseek_result"],
                        qwen_result=s["qwen_result"],
                        glm_result=s["glm_result"],
                        final_category=s["final_category"],
                        vote_type=s["vote_type"],
                        confidence=s["confidence"],
                        sentiment_score=s["sentiment_score"],
                        sentiment_std=s["sentiment_std"],
                        needs_review=s["needs_review"],
                    )
                    db.add(sentence)

                if company.short_name == company.stock_code and mda_name:
                    company.short_name = mda_name
                if company.company_name == company.stock_code and mda_name:
                    company.company_name = mda_name

                company_records += 1
                total_records += 1

            latest_record = (
                db.query(AnalysisRecord)
                .filter(AnalysisRecord.company_id == company.id)
                .order_by(AnalysisRecord.year.desc())
                .first()
            )
            if latest_record:
                latest_record.is_latest = True

            db.commit()

            if (idx + 1) % 100 == 0 or idx == total_companies - 1:
                print(f"  进度: {idx+1}/{total_companies} 家企业, "
                      f"累计 {total_records} 条年度记录 "
                      f"(当前: {company.stock_code} {company.company_name[:8]}, "
                      f"{company_records}个年份)")

        except Exception as e:
            errors += 1
            db.rollback()
            print(f"  错误: {company.stock_code} {company.company_name}: {e}")
            import traceback
            traceback.print_exc()
            if errors >= 20:
                print("错误过多，停止批量分析")
                break

    print(f"\n批量分析完成:")
    print(f"  处理企业: {total_companies} 家")
    print(f"  有文本数据: {companies_with_data} 家")
    print(f"  无文本跳过: {skipped_no_text} 家")
    print(f"  成功年度记录: {total_records} 条")
    print(f"  失败: {errors} 家")

    print(f"\n重新计算行业基准...")
    from app.services.industry_service import compute_industry_benchmarks, update_risk_levels, _update_warn_thresholds
    years = [target_year] if target_year else list(range(2012, 2026))
    for year in years:
        compute_industry_benchmarks(db, year)
    db.commit()

    for year in years:
        _update_warn_thresholds(db, year)
    db.commit()

    for year in years:
        update_risk_levels(db, year)
    db.commit()
    print("行业基准和风险等级更新完成!")


def main():
    parser = argparse.ArgumentParser(description="导入本地MD&A真实数据到数据库")
    parser.add_argument("--year", type=int, default=None, help="指定年份，默认所有年份")
    parser.add_argument("--analyze", action="store_true", help="导入后批量运行分析")
    parser.add_argument("--clear", action="store_true", help="导入前清除已有真实企业数据")
    args = parser.parse_args()

    import_companies(year=args.year, clear=args.clear, analyze=args.analyze)


if __name__ == "__main__":
    main()
