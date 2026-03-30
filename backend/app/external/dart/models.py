from pydantic import BaseModel


class DartDisclosure(BaseModel):
    """DART 공시 검색 결과 항목"""
    corp_code: str
    corp_name: str
    stock_code: str
    corp_cls: str
    report_nm: str
    rcept_no: str
    flr_nm: str
    rcept_dt: str
    rm: str

    @property
    def is_listed(self) -> bool:
        return self.corp_cls in ("Y", "K") and len(self.stock_code) == 6
