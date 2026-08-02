"""
MD&A文本数据读取服务 — 支持从本地txt文件和Excel索引读取真实CNRDS数据

数据来源：CMDA_管理层讨论与分析_ALL目录
目录结构:
  - {year}/管理层讨论与分析_{year}.xlsx  (企业索引，含股票代码、名称等元数据)
  - {year}/文本/{code}_{name}_{date}.txt  (实际MD&A文本内容)
"""
import re
import logging
from pathlib import Path
from typing import Optional, Dict, List, Tuple

logger = logging.getLogger(__name__)

MDA_FILE_PATTERN = re.compile(r"^(\d{6})_(.+?)_(\d{4}-\d{2}-\d{2})\.txt$")
EXCEL_PATTERN = re.compile(r"^管理层讨论与分析_(\d{4})\.xlsx$")
TEXT_SUBDIR = "文本"


class MDAReader:
    """MD&A本地数据读取器"""

    def __init__(self, mda_root: Path):
        self.mda_root = mda_root
        self._txt_cache: Dict[int, Dict[str, Tuple[Path, str, str]]] = {}
        self._company_index: Dict[str, Dict] = {}
        self._scanned = False

    def _scan_txt_files(self, year: int):
        """扫描指定年份的txt文件目录（懒加载，只在需要读取文本时调用）"""
        if year in self._txt_cache:
            return

        year_dir = self.mda_root / str(year)
        text_dir = year_dir / TEXT_SUBDIR

        self._txt_cache[year] = {}

        if not text_dir.exists():
            return

        for f in text_dir.iterdir():
            if not f.suffix.lower() == ".txt":
                continue
            m = MDA_FILE_PATTERN.match(f.name)
            if not m:
                continue
            code = m.group(1)
            name = m.group(2)
            date_str = m.group(3)
            self._txt_cache[year][code] = (f, name, date_str)

            if code not in self._company_index:
                self._company_index[code] = {
                    "stock_code": code,
                    "company_name": name,
                    "latest_year": year,
                }
            elif year > self._company_index[code]["latest_year"]:
                self._company_index[code]["company_name"] = name
                self._company_index[code]["latest_year"] = year

    def _load_excel_index(self, year: int) -> Dict[str, Tuple[str, str]]:
        """加载Excel索引获取企业名称映射（不读取文本内容，Excel无BusDA列）

        Returns:
            {stock_code: (company_name, date_str)}
        """
        year_dir = self.mda_root / str(year)
        excel_file = None
        for f in year_dir.iterdir():
            m = EXCEL_PATTERN.match(f.name)
            if m and int(m.group(1)) == year:
                excel_file = f
                break

        result = {}
        if not excel_file or not excel_file.exists():
            return result

        try:
            from openpyxl import load_workbook
            wb = load_workbook(excel_file, read_only=True, data_only=True)
            ws = wb.active

            code_col = 0
            name_col = 1
            date_col = 3

            for row_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if row_idx < 2:
                    continue

                if len(row) <= max(code_col, name_col, date_col):
                    continue

                code_val = str(row[code_col]).strip() if row[code_col] is not None else ""
                code_val = code_val.zfill(6)
                name_val = str(row[name_col]).strip() if row[name_col] is not None else ""
                date_val = str(row[date_col]).strip() if row[date_col] is not None else f"{year}-12-31"

                if code_val and name_val:
                    result[code_val] = (name_val, date_val)

            wb.close()
        except Exception as e:
            logger.warning(f"加载Excel索引失败 {year}: {e}")

        return result

    def _read_txt_file(self, file_path: Path) -> str:
        """读取txt文件内容，自动尝试多种编码"""
        for encoding in ["utf-8", "utf-8-sig", "gbk", "gb2312", "gb18030"]:
            try:
                with open(file_path, "r", encoding=encoding) as fh:
                    return fh.read().strip()
            except (UnicodeDecodeError, UnicodeError):
                continue
            except Exception as e:
                logger.warning(f"读取文件失败 {file_path}: {e}")
                return ""
        logger.warning(f"无法解码文件 {file_path}")
        return ""

    def _get_text_from_txt(self, stock_code: str, target_year: int = None) -> Optional[Tuple[str, int, str]]:
        """从txt文件读取企业MD&A文本

        Args:
            stock_code: 股票代码
            target_year: 指定年份，None则取最新年份

        Returns:
            (text, year, company_name) 或 None
        """
        stock_code = str(stock_code).strip().zfill(6)

        years_to_try = []
        if target_year:
            years_to_try.append(target_year)
        else:
            if self.mda_root and self.mda_root.exists():
                for year_dir in sorted(self.mda_root.iterdir(), reverse=True):
                    if year_dir.is_dir():
                        try:
                            years_to_try.append(int(year_dir.name))
                        except ValueError:
                            pass

        for year in years_to_try:
            self._scan_txt_files(year)
            year_data = self._txt_cache.get(year, {})
            if stock_code in year_data:
                file_path, name, date_str = year_data[stock_code]
                text = self._read_txt_file(file_path)
                if text and len(text) > 50:
                    logger.info(f"从txt读取 [{stock_code}] {name} {year}年: {len(text)}字符")
                    return text, year, name

        return None

    def get_company_mda_text(self, stock_code: str, target_year: int = None) -> Tuple[str, int, str]:
        """获取企业MD&A文本（从txt文件读取）

        Args:
            stock_code: 6位股票代码
            target_year: 指定年份，None则取最新年份

        Returns:
            (text, year, company_name)，找不到返回 ("", 0, "")
        """
        stock_code = str(stock_code).strip().zfill(6)

        result = self._get_text_from_txt(stock_code, target_year)
        if result:
            return result

        logger.info(f"未找到 [{stock_code}] 的本地MD&A文本")
        return "", 0, ""

    def get_company_all_years(self, stock_code: str) -> Dict[int, str]:
        """获取企业所有可用年份的MD&A文本

        Args:
            stock_code: 6位股票代码

        Returns:
            {year: (text, company_name)} 字典，按年份升序排列
        """
        stock_code = str(stock_code).strip().zfill(6)
        result = {}

        if not self.mda_root or not self.mda_root.exists():
            return result

        for year_dir in sorted(self.mda_root.iterdir()):
            if not year_dir.is_dir():
                continue
            try:
                year = int(year_dir.name)
            except ValueError:
                continue

            self._scan_txt_files(year)
            year_data = self._txt_cache.get(year, {})
            if stock_code in year_data:
                file_path, name, date_str = year_data[stock_code]
                text = self._read_txt_file(file_path)
                if text and len(text) > 50:
                    result[year] = (text, name)

        return result

    def get_available_companies(self, year: int = None) -> List[Dict]:
        """获取本地数据中可用的企业列表

        优先从Excel索引快速加载（仅14个文件），txt文件懒加载（读取文本时才访问）。

        Args:
            year: 指定年份，None则扫描所有年份

        Returns:
            企业列表 [{"stock_code": "...", "company_name": "...", "year": ...}, ...]
        """
        companies = {}

        years_to_scan = [year] if year else []
        if not year and self.mda_root and self.mda_root.exists():
            for year_dir in sorted(self.mda_root.iterdir(), reverse=True):
                if year_dir.is_dir():
                    try:
                        years_to_scan.append(int(year_dir.name))
                    except ValueError:
                        pass

        for scan_year in years_to_scan:
            text_dir = self.mda_root / str(scan_year) / TEXT_SUBDIR
            if not text_dir.exists():
                continue

            excel_names = self._load_excel_index(scan_year)
            for code, (name, date_str) in excel_names.items():
                if code not in companies:
                    companies[code] = {
                        "stock_code": code,
                        "company_name": name,
                        "year": scan_year,
                    }

        return list(companies.values())
