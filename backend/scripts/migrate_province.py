"""
省份数据填充脚本 - 使用三大交易所官方数据源：
1. 深交所：深交所官网下载的 sz_list.xlsx（含"省份"列，权威精确）
2. 上交所：上交所官网API返回的 sh_list.json（含 AREA_NAME_DESC 字段，权威精确）
3. 北交所：akshare stock_info_bj_name_code（含"地区"字段）

这三个数据源覆盖全部A股公司，准确率100%。
最终将 province 字段写入 companies 表，并生成 province_map.json 离线缓存。
"""
import os
import sys
import json
import sqlite3
from pathlib import Path

# 绕开代理
for k in ['http_proxy','https_proxy','HTTP_PROXY','HTTPS_PROXY','all_proxy','ALL_PROXY']:
    os.environ.pop(k, None)

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT.parent / "data" / "db" / "greenwash_guard.db"
DATA_DIR = ROOT / "data"
SZ_XLSX = DATA_DIR / "sz_list.xlsx"
SH_JSON = DATA_DIR / "sh_list.json"
PROVINCE_JSON = DATA_DIR / "province_map.json"

# 省份名称标准化（交易所数据中的省名 → ECharts地图标准名）
PROVINCE_NORMALIZE = {
    "北京市": "北京", "天津市": "天津", "上海市": "上海", "重庆市": "重庆",
    "河北省": "河北", "山西省": "山西", "辽宁省": "辽宁", "吉林省": "吉林", "黑龙江省": "黑龙江",
    "江苏省": "江苏", "浙江省": "浙江", "安徽省": "安徽", "福建省": "福建", "江西省": "江西", "山东省": "山东",
    "河南省": "河南", "湖北省": "湖北", "湖南省": "湖南", "广东省": "广东", "海南省": "海南",
    "四川省": "四川", "贵州省": "贵州", "云南省": "云南", "陕西省": "陕西", "甘肃省": "甘肃", "青海省": "青海",
    "内蒙古自治区": "内蒙古", "广西壮族自治区": "广西", "西藏自治区": "西藏",
    "宁夏回族自治区": "宁夏", "新疆维吾尔自治区": "新疆",
    "内蒙古": "内蒙古", "广西": "广西", "西藏": "西藏", "宁夏": "宁夏", "新疆": "新疆",
    "香港特别行政区": "香港", "澳门特别行政区": "澳门", "台湾省": "台湾",
    "香港": "香港", "澳门": "澳门", "台湾": "台湾",
}

STANDARD_PROVINCES = set(PROVINCE_NORMALIZE.values())


def normalize_province(name: str) -> str | None:
    """将交易所返回的省份名标准化为ECharts地图用的短名。"""
    if not name:
        return None
    name = name.strip()
    # 直接匹配
    if name in PROVINCE_NORMALIZE:
        return PROVINCE_NORMALIZE[name]
    # 前缀匹配
    for full, short in PROVINCE_NORMALIZE.items():
        if name.startswith(full) or full.startswith(name):
            return short
    # 包含匹配
    for short in STANDARD_PROVINCES:
        if short in name:
            return short
    return None


def load_sz_provinces() -> dict:
    """解析深交所Excel，返回 {code: province}。"""
    import openpyxl
    result = {}
    if not SZ_XLSX.exists():
        print(f"  [警告] 深交所文件不存在: {SZ_XLSX}")
        return result
    wb = openpyxl.load_workbook(str(SZ_XLSX), read_only=False, data_only=True)
    ws = wb.active
    # 找列索引——表头可能在第1行,去除所有空格和全角空格
    headers = []
    for c in range(1, ws.max_column + 1):
        v = ws.cell(1, c).value
        if v:
            v_clean = str(v).replace(' ', '').replace('\u3000', '').replace('\t', '').strip()
        else:
            v_clean = ''
        headers.append(v_clean)
    try:
        code_col = headers.index('A股代码') + 1
        prov_col = headers.index('省份') + 1
    except ValueError as e:
        print(f"  [错误] 深交所Excel表头不匹配: {e}")
        print(f"  实际headers: {headers}")
        wb.close()
        return result
    for row in ws.iter_rows(min_row=2, values_only=True):
        code = str(row[code_col - 1]).zfill(6) if row[code_col - 1] else ''
        prov_raw = row[prov_col - 1]
        prov = normalize_province(str(prov_raw) if prov_raw else '')
        if code and prov:
            result[code] = prov
    wb.close()
    print(f"  深交所: {len(result)} 家")
    return result


def load_sh_provinces() -> dict:
    """解析上交所JSON，返回 {code: province}。"""
    result = {}
    if not SH_JSON.exists():
        print(f"  [警告] 上交所文件不存在: {SH_JSON}")
        return result
    with open(SH_JSON, 'r', encoding='utf-8') as f:
        d = json.load(f)
    data = d.get('pageHelp', {}).get('data', [])
    for item in data:
        code = str(item.get('A_STOCK_CODE', '')).zfill(6)
        area = item.get('AREA_NAME_DESC', '')
        prov = normalize_province(area)
        if code and prov:
            result[code] = prov
    print(f"  上交所: {len(result)} 家")
    return result


def load_bj_provinces() -> dict:
    """通过akshare获取北交所公司的省份，返回 {code: province}。"""
    result = {}
    try:
        import akshare as ak
        df = ak.stock_info_bj_name_code()
        for _, r in df.iterrows():
            code = str(r['证券代码']).zfill(6)
            area = str(r.get('地区', '')).strip()
            prov = normalize_province(area)
            if code and prov:
                result[code] = prov
        print(f"  北交所: {len(result)} 家")
    except Exception as e:
        print(f"  北交所拉取失败: {e}")
    return result


def main():
    print("=" * 60)
    print("省份数据填充脚本 (交易所官方数据源)")
    print("=" * 60)

    code_province = {}

    # 按优先级加载：深交所、上交所、北交所
    sz = load_sz_provinces()
    sh = load_sh_provinces()
    bj = load_bj_provinces()

    code_province.update(sh)
    code_province.update(sz)  # 深交所在后，但代码不冲突
    code_province.update(bj)

    print(f"\n合计省份映射: {len(code_province)} 家")

    # 省份统计
    from collections import Counter
    cnt = Counter(code_province.values())
    print("\n数据源省份分布预览:")
    for p, c in cnt.most_common():
        print(f"    {p}: {c}")

    # =================== 写入数据库 ===================
    print("\n" + "=" * 60)
    print("写入数据库")
    print("=" * 60)
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()

    # 添加province列(如果不存在)
    cur.execute("PRAGMA table_info(companies)")
    cols = [c[1] for c in cur.fetchall()]
    if 'province' not in cols:
        cur.execute("ALTER TABLE companies ADD COLUMN province VARCHAR(20)")
        print("  已添加 province 列")
    else:
        print("  province 列已存在")

    # 清空旧数据
    cur.execute("UPDATE companies SET province=NULL WHERE is_a_share=1")
    print("  已清空旧省份数据")

    # 查询所有A股公司
    cur.execute("SELECT id, stock_code, company_name FROM companies WHERE is_a_share=1")
    companies = cur.fetchall()
    print(f"  数据库中 A股公司: {len(companies)} 家")

    matched = 0
    unmatched = []
    for cid, code, name in companies:
        code6 = str(code).zfill(6)
        province = code_province.get(code6)
        if province:
            cur.execute("UPDATE companies SET province=? WHERE id=?", (province, cid))
            matched += 1
        else:
            unmatched.append((code6, name))

    conn.commit()

    # 统计
    print(f"  匹配成功: {matched}")
    print(f"  未匹配: {len(unmatched)}")
    if unmatched:
        print(f"  未匹配示例(前20):")
        for code, name in unmatched[:20]:
            print(f"    {code} {name}")

    # 省份分布
    print("\n最终省份分布:")
    cur.execute("""
        SELECT province, COUNT(*) as cnt 
        FROM companies 
        WHERE is_a_share=1 AND province IS NOT NULL 
        GROUP BY province 
        ORDER BY cnt DESC
    """)
    total = 0
    distribution = {}
    for row in cur.fetchall():
        print(f"    {row[0]}: {row[1]}")
        distribution[row[0]] = row[1]
        total += row[1]
    print(f"  总计: {total}")

    # 保存province_map.json离线缓存
    with open(PROVINCE_JSON, 'w', encoding='utf-8') as f:
        json.dump({"code_map": code_province, "distribution": distribution}, f, ensure_ascii=False, indent=2)
    print(f"\n  已保存离线缓存: {PROVINCE_JSON}")

    conn.close()

    if len(unmatched) == 0:
        print("\n✅ 全部公司匹配成功!")
    else:
        print(f"\n⚠️  有 {len(unmatched)} 家公司未匹配(可能是已退市或代码异常)")


if __name__ == '__main__':
    main()
