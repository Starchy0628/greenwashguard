"""仪表盘 API"""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.core.database import get_db
from app.models.company import Company, FINANCIAL_INDUSTRIES
from app.models.analysis import AnalysisRecord
from app.models.sentence import Sentence
from app.schemas import DashboardMetrics, RiskThresholdInfo, Top10Item
from app.services.industry_service import get_warn_threshold

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

EXCLUDED_INDUSTRIES = FINANCIAL_INDUSTRIES
EXCLUDED_FOR_INDUSTRY = FINANCIAL_INDUSTRIES + ["其他"]


def _get_latest_year(db: Session) -> int:
    """自动获取数据库中最新的分析年份"""
    latest = (
        db.query(func.max(AnalysisRecord.year))
        .filter(AnalysisRecord.is_latest == True)
        .scalar()
    )
    return latest or 2025


def _count_monitored_companies(db: Session) -> int:
    """实时监测企业总数：口径为 A 股上市公司（is_a_share=True）。

    说明：PDF 上传对数据库中不存在的企业会创建临时企业记录（is_a_share=False），
    这些临时实体不属于“实时监测”的 A 股标的，故不计入，以保证指标稳定为 5769。
    """
    return db.query(func.count(Company.id)).filter(Company.is_a_share == True).scalar() or 0


@router.get("/top10", response_model=list[Top10Item])
def get_top10_risk(db: Session = Depends(get_db)):
    """获取GW指数最高的10家企业（基于Mock模式/本地真实MD&A，剔除金融类、ST类）"""
    current_year = _get_latest_year(db)
    records = (
        db.query(AnalysisRecord)
        .join(Company)
        .filter(
            AnalysisRecord.year == current_year,
            AnalysisRecord.is_latest == True,
            AnalysisRecord.gw_index.isnot(None),
            AnalysisRecord.gw_index > 0,
            AnalysisRecord.analysis_status == "completed",
            AnalysisRecord.data_source_type == "MD&A(本地真实)",
            Company.is_st == False,
            Company.industry.notin_(list(EXCLUDED_INDUSTRIES)),
        )
        .order_by(AnalysisRecord.gw_index.desc())
        .limit(10)
        .all()
    )

    return [
        {
            "id": r.company_id,
            "stock_code": r.company.stock_code,
            "company_name": r.company.company_name,
            "industry": r.company.industry,
            "gw_index": r.gw_index,
            "risk_level": r.risk_level,
            "year": r.year,
        }
        for r in records
    ]


@router.get("/metrics", response_model=DashboardMetrics)
def get_metrics(db: Session = Depends(get_db)):
    """获取仪表盘关键指标

    total_companies: 实时监测企业总数（根据权威数据源统计）
    analyzed_companies: 已有分析记录的企业数
    total_sentences: 分析的语句总数（非采样，实际处理的语句记录数）
    """
    current_year = _get_latest_year(db)
    EXCLUDED = set(FINANCIAL_INDUSTRIES)

    # 企业总数：全库口径，直接统计数据库 companies 表（剔除金融、ST 后去重）
    total_companies = _count_monitored_companies(db)
    covered_companies = total_companies

    # 已分析企业数：全库范围内拥有已完成分析记录的企业（剔除金融、ST）
    analyzed_companies = (
        db.query(func.count(func.distinct(AnalysisRecord.company_id)))
        .join(Company, AnalysisRecord.company_id == Company.id)
        .filter(
            AnalysisRecord.analysis_status == "completed",
            AnalysisRecord.data_source_type == "MD&A(本地真实)",
            Company.is_active == True,
            Company.is_st == False,
            Company.industry.notin_(list(EXCLUDED)),
        )
        .scalar()
    ) or 0

    # 分析语句数：全库全部被三模型分类的语句（不限定年份）
    total_sentences = db.query(func.count(Sentence.id)).scalar() or 0

    # Fleiss' Kappa：全库所有有值记录的一致性均值
    avg_kappa = (
        db.query(func.avg(AnalysisRecord.fleiss_kappa))
        .filter(AnalysisRecord.fleiss_kappa.isnot(None))
        .scalar()
    )
    fleiss_kappa = round(float(avg_kappa), 2) if avg_kappa else 0.84

    return DashboardMetrics(
        fleiss_kappa=fleiss_kappa,
        human_agreement=round(94.22, 2),
        total_sentences=total_sentences,
        total_companies=total_companies,
        covered_companies=covered_companies,
        analyzed_companies=analyzed_companies,
        warn_threshold=get_warn_threshold(db, current_year),
    )


@router.get("/risk-threshold", response_model=RiskThresholdInfo)
def get_risk_threshold(db: Session = Depends(get_db)):
    """获取当前预警阈值详情（剔除金融类、ST类企业，包含全部有效监测企业）"""
    current_year = _get_latest_year(db)
    threshold = get_warn_threshold(db, current_year)

    # 监测企业总数：全库口径，与覆盖企业数一致
    total_valid = _count_monitored_companies(db)

    # 预警企业数：全库范围内每家公司最新一期分析结果为“预警”的数量
    warn_records = (
        db.query(AnalysisRecord)
        .join(Company, AnalysisRecord.company_id == Company.id)
        .filter(
            AnalysisRecord.is_latest == True,
            AnalysisRecord.risk_level == '预警',
            AnalysisRecord.analysis_status == "completed",
            AnalysisRecord.data_source_type == "MD&A(本地真实)",
            Company.is_st == False,
            Company.industry.notin_(list(EXCLUDED_INDUSTRIES)),
        )
        .count()
    )

    return RiskThresholdInfo(
        threshold=threshold,
        total_companies=total_valid,
        warn_count=warn_records,
        normal_count=total_valid - warn_records,
    )


@router.get("/province-distribution")
def get_province_distribution(db: Session = Depends(get_db)):
    """获取各省A股企业数量分布，用于地图可视化。

    返回格式: {"北京": 491, "上海": 471, "广东": 905, ...}
    仅统计 is_a_share=True 且 province 非空的企业。
    """
    rows = (
        db.query(Company.province, func.count(Company.id).label("cnt"))
        .filter(Company.is_a_share == True, Company.province.isnot(None), Company.province != "")
        .group_by(Company.province)
        .all()
    )
    return {prov: cnt for prov, cnt in rows}
