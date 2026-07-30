"""국내주식 API 래퍼 (시세 조회, 주문, 잔고)"""

import asyncio

import structlog

from app.external.kis.constants import API_PATHS
from app.external.kis.models import (
    AccountAssetSummary,
    AskingPrice,
    BalanceItem,
    BalanceSummary,
    DailyPrice,
    ExecutionItem,
    IndexDailyBar,
    IndexPrice,
    MinutePrice,
    OrderResponse,
    RankItem,
    StockPrice,
)
from app.external.kis.rest_client import KisRestClient

logger = structlog.get_logger()


class KisDomesticStock:
    """국내주식 API"""

    def __init__(self, client: KisRestClient) -> None:
        self._client = client
        self._account_no = client.auth.account_no
        self._cano = self._account_no.split("-")[0] if "-" in self._account_no else self._account_no[:8]
        self._acnt_prdt_cd = self._account_no.split("-")[1] if "-" in self._account_no else self._account_no[8:]

    # --- 시세 조회 ---

    async def get_price(self, stock_code: str) -> StockPrice:
        """현재가 시세 조회"""
        params = {"fid_cond_mrkt_div_code": "J", "fid_input_iscd": stock_code}
        data = await self._client.get(API_PATHS["price"], "price", params=params)
        output = data.get("output", {})
        return StockPrice(
            stock_code=stock_code,
            stock_name=output.get("hts_kor_isnm", ""),
            current_price=int(output.get("stck_prpr", 0)),
            change_price=int(output.get("prdy_vrss", 0)),
            change_rate=float(output.get("prdy_ctrt", 0)),
            volume=int(output.get("acml_vol", 0)),
            open_price=int(output.get("stck_oprc", 0)),
            high_price=int(output.get("stck_hgpr", 0)),
            low_price=int(output.get("stck_lwpr", 0)),
            trading_value=int(output.get("acml_tr_pbmn", 0)),
            market_cap_oku=int(output.get("hts_avls", 0) or 0),  # 시가총액 (억원 단위)
            prev_volume_rate_pct=float(output.get("prdy_vrss_vol_rate", 0) or 0),
        )

    async def get_stock_name(self, stock_code: str) -> str:
        """종목명(약어명) 조회 — 상품기본조회(search-stock-info).

        inquire-price(get_price)는 hts_kor_isnm를 빈값으로 반환하므로 종목명 해석엔
        이 엔드포인트를 쓴다. prdt_abrv_name(약어명) 우선, 없으면 prdt_name(정식명).
        """
        params = {"PRDT_TYPE_CD": "300", "PDNO": stock_code}
        data = await self._client.get(API_PATHS["search_info"], "search_info", params=params)
        output = data.get("output", {})
        return output.get("prdt_abrv_name") or output.get("prdt_name") or ""

    async def get_asking_price(self, stock_code: str) -> AskingPrice:
        """호가/예상체결 조회"""
        params = {"fid_cond_mrkt_div_code": "J", "fid_input_iscd": stock_code}
        data = await self._client.get(API_PATHS["asking_price"], "asking_price", params=params)
        output = data.get("output1", {})

        ask_prices = [int(output.get(f"askp{i}", 0)) for i in range(1, 11)]
        bid_prices = [int(output.get(f"bidp{i}", 0)) for i in range(1, 11)]
        ask_volumes = [int(output.get(f"askp_rsqn{i}", 0)) for i in range(1, 11)]
        bid_volumes = [int(output.get(f"bidp_rsqn{i}", 0)) for i in range(1, 11)]

        return AskingPrice(
            stock_code=stock_code,
            ask_prices=ask_prices,
            bid_prices=bid_prices,
            ask_volumes=ask_volumes,
            bid_volumes=bid_volumes,
        )

    async def get_daily_price(self, stock_code: str, period: str = "D") -> list[DailyPrice]:
        """일자별 시세 조회"""
        params = {
            "fid_cond_mrkt_div_code": "J",
            "fid_input_iscd": stock_code,
            "fid_period_div_code": period,
            "fid_org_adj_prc": "0",
        }
        data = await self._client.get(API_PATHS["daily_price"], "daily_price", params=params)
        items = data.get("output", [])
        return [
            DailyPrice(
                date=item.get("stck_bsop_date", ""),
                close_price=int(item.get("stck_clpr", 0)),
                open_price=int(item.get("stck_oprc", 0)),
                high_price=int(item.get("stck_hgpr", 0)),
                low_price=int(item.get("stck_lwpr", 0)),
                volume=int(item.get("acml_vol", 0)),
            )
            for item in items
            if item.get("stck_bsop_date")
        ]

    async def get_daily_price_range(
        self, stock_code: str, start_date: str, end_date: str, period: str = "D"
    ) -> list[DailyPrice]:
        """기간 지정 일/주/월봉 조회 (inquire-daily-itemchartprice).

        start_date/end_date: YYYYMMDD. KIS는 한 호출에 최대 100건 반환하므로,
        end_date 를 거슬러 100건 단위로 페이지네이션한다. 최대 2년치로 제한.
        """
        from datetime import datetime, timedelta

        max_start = (datetime.strptime(end_date, "%Y%m%d") - timedelta(days=730)).strftime("%Y%m%d")
        effective_start = max(start_date, max_start)

        merged: dict[str, DailyPrice] = {}
        cursor_end = end_date
        for _ in range(10):  # 100건 × 10 = 1000건 안전장치
            params = {
                "fid_cond_mrkt_div_code": "J",
                "fid_input_iscd": stock_code,
                "fid_input_date_1": effective_start,
                "fid_input_date_2": cursor_end,
                "fid_period_div_code": period,
                "fid_org_adj_prc": "0",
            }
            data = await self._client.get(API_PATHS["daily_itemchartprice"], "daily_itemchartprice", params=params)
            items = [i for i in data.get("output2", []) if i.get("stck_bsop_date")]
            if not items:
                break
            for item in items:
                merged[item["stck_bsop_date"]] = DailyPrice(
                    date=item.get("stck_bsop_date", ""),
                    close_price=int(item.get("stck_clpr", 0) or 0),
                    open_price=int(item.get("stck_oprc", 0) or 0),
                    high_price=int(item.get("stck_hgpr", 0) or 0),
                    low_price=int(item.get("stck_lwpr", 0) or 0),
                    volume=int(item.get("acml_vol", 0) or 0),
                )
            earliest = min(item["stck_bsop_date"] for item in items)
            if earliest <= effective_start or len(items) < 100:
                break
            prev = (datetime.strptime(earliest, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
            cursor_end = prev
        return sorted(merged.values(), key=lambda d: d.date)

    async def get_monthly_prices(self, stock_code: str, start_date: str, end_date: str) -> list[DailyPrice]:
        """월봉(수정주가) 조회. start/end: YYYYMMDD. 100건/호출, 상한 없이 페이지네이션.

        get_daily_price_range 와 달리 2년 상한이 없고 period=M·수정주가를 쓴다
        (라이브용 get_daily_price_range 는 변경하지 않음).

        fid_org_adj_prc="0" = 수정주가 (2026-07-23 라이브 실측으로 확정).
        삼성전자 005930 50:1 액면분할(2018-05-04) 전후 월봉 종가:
          adj=0 → 2018-03 49,219 / 2018-04 52,999 / 2018-05 50,700  (연속 = 수정주가)
          adj=1 → 2018-03 2,461,000 / 2018-04 2,650,000 / 2018-05 50,700  (단절 = 원주가)
        2,650,000 / 50 = 53,000 ≈ 52,999 로 분할비가 정확히 반영됨.
        """
        from datetime import datetime, timedelta

        merged: dict[str, DailyPrice] = {}
        cursor_end = end_date
        for _ in range(60):  # 월봉 60페이지 = 6000개월 안전장치
            params = {
                "fid_cond_mrkt_div_code": "J",
                "fid_input_iscd": stock_code,
                "fid_input_date_1": start_date,
                "fid_input_date_2": cursor_end,
                "fid_period_div_code": "M",
                "fid_org_adj_prc": "0",  # 수정주가 (2026-07-23 실측 확정, docstring 참고)
            }
            data = await self._client.get(API_PATHS["daily_itemchartprice"], "daily_itemchartprice", params=params)
            items = [i for i in data.get("output2", []) if i.get("stck_bsop_date")]
            if not items:
                break
            for item in items:
                merged[item["stck_bsop_date"]] = DailyPrice(
                    date=item.get("stck_bsop_date", ""),
                    close_price=int(item.get("stck_clpr", 0) or 0),
                    open_price=int(item.get("stck_oprc", 0) or 0),
                    high_price=int(item.get("stck_hgpr", 0) or 0),
                    low_price=int(item.get("stck_lwpr", 0) or 0),
                    volume=int(item.get("acml_vol", 0) or 0),
                )
            earliest = min(item["stck_bsop_date"] for item in items)
            if earliest <= start_date or len(items) < 100:
                break
            cursor_end = (datetime.strptime(earliest, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
        return sorted(merged.values(), key=lambda d: d.date)

    async def get_minute_chart(self, stock_code: str, start_time: str = "160000") -> list[MinutePrice]:
        """분봉 조회 (당일 데이터만 제공)

        start_time: 조회 기준 시간 (HHMMSS). 해당 시간 이전 분봉을 최대 30건 반환.
                    미래 시간 입력 시 현재까지의 분봉이 조회됨.
                    기본값 "160000"(16시)이면 당일 전체 분봉 조회.
        """
        params = {
            "fid_etc_cls_code": "",
            "fid_cond_mrkt_div_code": "J",
            "fid_input_iscd": stock_code,
            "fid_input_hour_1": start_time,
            "fid_pw_data_incu_yn": "N",
        }
        data = await self._client.get(API_PATHS["minute_chart"], "minute_chart", params=params)
        items = data.get("output2", [])
        return [
            MinutePrice(
                time=item.get("stck_cntg_hour", ""),
                close_price=int(item.get("stck_prpr", 0)),
                open_price=int(item.get("stck_oprc", 0)),
                high_price=int(item.get("stck_hgpr", 0)),
                low_price=int(item.get("stck_lwpr", 0)),
                volume=int(item.get("cntg_vol", 0)),
            )
            for item in items
            if item.get("stck_cntg_hour")
        ]

    async def get_today_full_minutes(self, stock_code: str) -> list[MinutePrice]:
        """당일 전체 1분봉 조회 (09:00~현재).

        KIS API는 한 번에 30건만 반환하므로, 조회 시작 시각을 1분씩 거슬러
        연속 구간으로 반복 호출하여 전체 장중 데이터를 모은다.
        """
        from datetime import datetime

        from app.common.market.timezone import KST

        now_kst = datetime.now(KST)
        # 장 종료 이후면 15:30부터, 아니면 현재 시각부터
        if now_kst.hour >= 16 or (now_kst.hour == 15 and now_kst.minute >= 30):
            end_time = "153000"
        else:
            end_time = now_kst.strftime("%H%M%S")

        all_items: dict[str, MinutePrice] = {}  # 시간 키로 중복 제거
        max_iterations = 15  # 안전장치 (30분 × 15 = 7.5시간)

        for i in range(max_iterations):
            # 연속 배치를 딜레이 없이 버스트하면(차트 1회 = 최대 15콜) KIS abnormal-traffic
            # 차단 위험 → 첫 호출 외엔 호출 간 짧게 분산.
            if i > 0:
                await asyncio.sleep(0.15)
            batch = await self.get_minute_chart(stock_code, start_time=end_time)
            if not batch:
                break

            for item in batch:
                all_items.setdefault(item.time, item)

            # 마지막(가장 이른) 항목의 시간으로 다음 호출
            earliest = batch[-1].time  # output2는 최신→과거 순서
            if earliest <= "090000":
                break

            # 1분 감소(연속 구간 보장: 중간 누락 방지)
            h, m = int(earliest[:2]), int(earliest[2:4])
            total_min = h * 60 + m - 1
            if total_min < 540:  # 09:00 = 540분
                break
            end_time = f"{total_min // 60:02d}{total_min % 60:02d}00"

        return sorted(all_items.values(), key=lambda x: x.time)

    async def get_minutes_by_date(self, stock_code: str, date: str) -> list[MinutePrice]:
        """과거 특정일의 1분봉 조회 (09:00~15:30).

        date: YYYYMMDD. KIS 과거일 분봉 API는 한 호출에 ~30건만 반환하므로,
        get_today_full_minutes 와 동일하게 기준 시각을 거슬러 배치 반복한다.
        """
        all_items: dict[str, MinutePrice] = {}
        end_time = "153000"
        for _ in range(20):
            params = {
                "fid_etc_cls_code": "",
                "fid_cond_mrkt_div_code": "J",
                "fid_input_iscd": stock_code,
                "fid_input_date_1": date,
                "fid_input_hour_1": end_time,
                "fid_pw_data_incu_yn": "N",
                "fid_fake_tick_incu_yn": "",
            }
            data = await self._client.get(API_PATHS["minute_by_date"], "minute_by_date", params=params)
            batch = [
                MinutePrice(
                    time=item.get("stck_cntg_hour", ""),
                    close_price=int(item.get("stck_prpr", 0) or 0),
                    open_price=int(item.get("stck_oprc", 0) or 0),
                    high_price=int(item.get("stck_hgpr", 0) or 0),
                    low_price=int(item.get("stck_lwpr", 0) or 0),
                    volume=int(item.get("cntg_vol", 0) or 0),
                )
                for item in data.get("output2", [])
                if item.get("stck_cntg_hour")
            ]
            if not batch:
                break
            for m in batch:
                all_items.setdefault(m.time, m)
            earliest = min(m.time for m in batch)
            if earliest <= "090000":
                break
            h, mm = int(earliest[:2]), int(earliest[2:4])
            total_min = h * 60 + mm - 1
            if total_min < 540:
                break
            end_time = f"{total_min // 60:02d}{total_min % 60:02d}00"
        return sorted(all_items.values(), key=lambda x: x.time)

    async def get_index_change_rate(self, index_code: str = "0001") -> float:
        """KOSPI(0001) 또는 KOSDAQ(1001) 지수 전일 대비 등락률(%) 조회.

        업종 현재지수 TR(FHPUP02100000)을 쓴다. 주식 현재가 TR(FHKST01010100)은
        `fid_cond_mrkt_div_code` 로 "J"(주식)만 받아 "U"(업종)를 주면
        `ERROR INVALID FID_COND_MRKT_DIV_CODE` 로 거부한다.

        Returns:
            float: 등락률. 예) -1.5 = -1.5%
        """
        params = {"fid_cond_mrkt_div_code": "U", "fid_input_iscd": index_code}
        data = await self._client.get(API_PATHS["index_price"], "index_price", params=params)
        output = data.get("output", {})
        return float(output.get("bstp_nmix_prdy_ctrt", 0) or 0)

    # --- 주문 ---

    async def buy_order(self, stock_code: str, quantity: int, price: int = 0) -> OrderResponse:
        """현금 매수 주문"""
        order_type = "01" if price == 0 else "00"  # 01: 시장가, 00: 지정가
        body = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "PDNO": stock_code,
            "ORD_DVSN": order_type,
            "ORD_QTY": str(quantity),
            "ORD_UNPR": str(price),
        }
        data = await self._client.post(API_PATHS["order_cash"], "buy", body=body)
        output = data.get("output", {})
        return OrderResponse(
            order_no=output.get("ODNO", ""),
            order_time=output.get("ORD_TMD", ""),
            is_success=data.get("rt_cd") == "0",
            message=data.get("msg1", ""),
        )

    async def sell_order(self, stock_code: str, quantity: int, price: int = 0) -> OrderResponse:
        """현금 매도 주문"""
        order_type = "01" if price == 0 else "00"
        body = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "PDNO": stock_code,
            "ORD_DVSN": order_type,
            "ORD_QTY": str(quantity),
            "ORD_UNPR": str(price),
        }
        data = await self._client.post(API_PATHS["order_cash"], "sell", body=body)
        output = data.get("output", {})
        return OrderResponse(
            order_no=output.get("ODNO", ""),
            order_time=output.get("ORD_TMD", ""),
            is_success=data.get("rt_cd") == "0",
            message=data.get("msg1", ""),
        )

    async def cancel_order(self, order_no: str, stock_code: str, quantity: int) -> OrderResponse:
        """주문 취소"""
        body = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "KRX_FWDG_ORD_ORGNO": "",
            "ORGN_ODNO": order_no,
            "ORD_DVSN": "00",
            "RVSE_CNCL_DVSN_CD": "02",  # 02: 취소
            "ORD_QTY": str(quantity),
            "ORD_UNPR": "0",
            "QTY_ALL_ORD_YN": "Y",
        }
        data = await self._client.post(API_PATHS["order_cancel"], "cancel", body=body)
        output = data.get("output", {})
        return OrderResponse(
            order_no=output.get("ODNO", ""),
            order_time=output.get("ORD_TMD", ""),
            is_success=data.get("rt_cd") == "0",
            message=data.get("msg1", ""),
        )

    async def modify_order(
        self,
        order_no: str,
        stock_code: str,
        quantity: int,
        price: int,
        *,
        qty_all: bool = True,
        order_type: str = "00",
    ) -> OrderResponse:
        """주문 정정 — 원주문 번호의 가격/수량을 수정한다.

        KIS `/uapi/domestic-stock/v1/trading/order-rvsecncl` 동일 엔드포인트,
        `RVSE_CNCL_DVSN_CD="01"` (정정) 로 호출. 체결 전/부분체결 상태의 주문만 정정 가능.

        Args:
            order_no: 원주문번호 (ORGN_ODNO)
            stock_code: 종목코드 (API 요구사항은 아니지만 로깅/일관성용)
            quantity: 정정 수량 (qty_all=True 면 전량 정정)
            price: 정정 가격 (지정가)
            qty_all: 잔량 전부 정정 여부 (Y/N)
            order_type: ORD_DVSN. 00=지정가, 01=시장가

        Returns:
            OrderResponse — is_success=True 시 정정 접수 완료.
        """
        body = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "KRX_FWDG_ORD_ORGNO": "",
            "ORGN_ODNO": order_no,
            "ORD_DVSN": order_type,
            "RVSE_CNCL_DVSN_CD": "01",  # 01: 정정
            "ORD_QTY": str(quantity),
            "ORD_UNPR": str(price),
            "QTY_ALL_ORD_YN": "Y" if qty_all else "N",
        }
        data = await self._client.post(API_PATHS["order_cancel"], "modify", body=body)
        output = data.get("output", {})
        return OrderResponse(
            order_no=output.get("ODNO", ""),
            order_time=output.get("ORD_TMD", ""),
            is_success=data.get("rt_cd") == "0",
            message=data.get("msg1", ""),
        )

    # --- 잔고 ---

    async def get_balance(self) -> BalanceSummary:
        """잔고 조회"""
        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "",
            "INQR_DVSN": "02",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "01",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        data = await self._client.get(API_PATHS["balance"], "balance", params=params)
        output1 = data.get("output1", [])
        output2 = data.get("output2", [{}])

        items = [
            BalanceItem(
                stock_code=item.get("pdno", ""),
                stock_name=item.get("prdt_name", ""),
                quantity=int(item.get("hldg_qty", 0)),
                sellable_quantity=int(item.get("ord_psbl_qty", 0)),
                average_price=int(item.get("pchs_avg_pric", "0").split(".")[0]),
                current_price=int(item.get("prpr", 0)),
                eval_amount=int(item.get("evlu_amt", 0)),
                profit_loss=int(item.get("evlu_pfls_amt", 0)),
                profit_rate=float(item.get("evlu_pfls_rt", 0)),
            )
            for item in output1
            if int(item.get("hldg_qty", 0)) > 0
        ]

        summary_data = output2[0] if output2 else {}
        deposit = int(summary_data.get("dnca_tot_amt", 0))
        purchase_amount = int(summary_data.get("pchs_amt_smtl_amt", 0))
        return BalanceSummary(
            total_eval_amount=int(summary_data.get("tot_evlu_amt", 0)),
            stock_eval_amount=int(summary_data.get("scts_evlu_amt", 0)),
            total_profit_loss=int(summary_data.get("evlu_pfls_smtl_amt", 0)),
            deposit=deposit,
            next_day_settlement_amount=int(summary_data.get("nxdy_excc_amt", 0)),
            d2_settlement_amount=int(summary_data.get("prvs_rcdl_excc_amt", 0)),
            purchase_amount=purchase_amount,
            net_asset=int(summary_data.get("nass_amt", 0)),
            items=items,
        )

    async def get_executions(self) -> list[ExecutionItem]:
        """당일 체결내역 조회 (개별 건)"""
        summary = await self.get_execution_summary()
        return summary.items

    async def get_execution_summary(self):  # -> ExecutionSummary
        """당일 체결 요약 — output1(개별) + output2(합계)"""
        from app.common.market.timezone import now_kst as _now_kst
        from app.external.kis.models import ExecutionSummary

        now_kst = _now_kst()
        today = now_kst.strftime("%Y%m%d")

        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "INQR_STRT_DT": today,
            "INQR_END_DT": today,
            "SLL_BUY_DVSN_CD": "00",  # 00: 전체
            "INQR_DVSN": "00",  # 00: 역순
            "PDNO": "",
            "CCLD_DVSN": "01",  # 01: 체결
            "ORD_GNO_BRNO": "",
            "ODNO": "",
            "INQR_DVSN_3": "00",
            "INQR_DVSN_1": "",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        data = await self._client.get(API_PATHS["executions"], "executions", params=params)

        # output1: 개별 체결 건
        raw_items = data.get("output1", [])
        items = [
            ExecutionItem(
                order_date=item.get("ord_dt", ""),
                order_no=item.get("odno", ""),
                stock_code=item.get("pdno", ""),
                stock_name=item.get("prdt_name", ""),
                side="buy" if item.get("sll_buy_dvsn_cd") == "02" else "sell",
                quantity=int(item.get("tot_ccld_qty", 0)),
                price=int(item.get("avg_prvs", "0").split(".")[0]),
                total_amount=int(item.get("tot_ccld_amt", 0)),
                order_time=item.get("ord_tmd", ""),
            )
            for item in raw_items
            if int(item.get("tot_ccld_qty", 0)) > 0
        ]

        # output2: 합계 요약 (KIS가 제공하는 정확한 합계)
        output2 = data.get("output2", {})
        # output2가 리스트인 경우 첫 번째 요소 사용
        if isinstance(output2, list):
            output2 = output2[0] if output2 else {}

        buy_items = [i for i in items if i.side == "buy"]
        sell_items = [i for i in items if i.side == "sell"]

        # KIS output2 필드 우선, 없으면 output1에서 계산
        buy_amount = int(output2.get("pchs_amt", 0)) or sum(i.total_amount for i in buy_items)
        sell_amount = int(output2.get("sll_amt", 0)) or sum(i.total_amount for i in sell_items)
        realized_profit = int(output2.get("rlzt_pfls", 0))

        return ExecutionSummary(
            buy_count=len(buy_items),
            sell_count=len(sell_items),
            buy_amount=buy_amount,
            sell_amount=sell_amount,
            total_count=len(items),
            realized_profit=realized_profit,
            items=items,
        )

    async def get_buyable_amount(self, stock_code: str, price: int) -> int:
        """매수 가능 금액 조회"""
        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "PDNO": stock_code,
            "ORD_UNPR": str(price),
            "ORD_DVSN": "00",
        }
        data = await self._client.get(API_PATHS["buyable"], "buyable", params=params)
        output = data.get("output", {})
        return int(output.get("nrcvb_buy_amt", 0))

    async def get_account_balance(self) -> AccountAssetSummary:
        """투자계좌 자산현황 조회 (inquire-account-balance).

        Why: inquire-balance(주식잔고조회)의 tot_evlu_amt는 미정산 매도대금까지 합산해
        HTS의 "총자산"보다 부풀려진다. 이 API는 HTS 화면과 일치하는 값을 제공한다.
        """
        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "INQR_DVSN_1": "",
            "BSPR_BF_DT_APLY_YN": "",
        }
        data = await self._client.get(API_PATHS["account_balance"], "account_balance", params=params)
        output2 = data.get("output2", {})
        if isinstance(output2, list):
            output2 = output2[0] if output2 else {}
        return AccountAssetSummary(
            total_asset_amount=int(output2.get("tot_asst_amt", 0)),
            purchase_amount_total=int(output2.get("pchs_amt_smtl", 0)),
            evaluation_amount_total=int(output2.get("evlu_amt_smtl", 0)),
            evaluation_profit_loss=int(output2.get("evlu_pfls_amt_smtl", 0)),
            deposit=int(output2.get("dncl_amt", 0)),
        )

    async def get_orderable_cash(self) -> int:
        """주문가능금액 조회 — 매수가능조회 API의 nrcvb_buy_amt(미수없는매수금액).

        Why: ord_psbl_cash 단독은 출금가능금액(현재 정산된 현금)만 반영하여 미정산 매도
        대금(ruse_psbl_amt)을 빼먹는다. KIS HTS의 "주문가능금액"과 일치하는 값은
        nrcvb_buy_amt = ord_psbl_cash + ruse_psbl_amt - 수수료/세금 예약.
        종목·단가 영향을 제거하기 위해 KODEX 200(069500)/1원 더미로 호출한다.
        """
        params = {
            "CANO": self._cano,
            "ACNT_PRDT_CD": self._acnt_prdt_cd,
            "PDNO": "069500",
            "ORD_UNPR": "1",
            "ORD_DVSN": "00",
            "CMA_EVLU_AMT_ICLD_YN": "N",
            "OVRS_ICLD_YN": "N",
        }
        data = await self._client.get(API_PATHS["buyable"], "buyable", params=params)
        output = data.get("output", {})
        return int(output.get("nrcvb_buy_amt", 0))

    # --- 지수 ---

    async def get_index_price(self, index_code: str) -> IndexPrice:
        """국내업종 현재 지수 조회. index_code: 0001=KOSPI, 1001=KOSDAQ."""
        params = {
            "fid_cond_mrkt_div_code": "U",
            "fid_input_iscd": index_code,
        }
        data = await self._client.get(API_PATHS["index_price"], "index_price", params=params)
        output = data.get("output", {})
        return IndexPrice(
            index_code=index_code,
            value=float(output.get("bstp_nmix_prpr", 0) or 0),
            change=float(output.get("bstp_nmix_prdy_vrss", 0) or 0),
            change_rate=float(output.get("bstp_nmix_prdy_ctrt", 0) or 0),
        )

    async def get_index_daily_range(self, index_code: str, start_date: str, end_date: str) -> list[IndexDailyBar]:
        """국내업종 일자별 지수 OHLC 조회 (inquire-daily-indexchartprice, TR FHKUP03500100).

        index_code: 0001=KOSPI, 1001=KOSDAQ. start/end: YYYYMMDD. 이 TR은 한 호출에 최대
        50건(최근일자 우선)만 반환하므로, end 를 거슬러 페이지네이션한다(최대 2년치).
        주의: stock daily(get_daily_price_range)는 100건/호출이지만 index daily는 50건이라
        'len<100' 종료 조건을 쓰면 첫 페이지에서 멈춘다 → earliest 진행으로만 종료.
        """
        from datetime import datetime, timedelta

        max_start = (datetime.strptime(end_date, "%Y%m%d") - timedelta(days=730)).strftime("%Y%m%d")
        effective_start = max(start_date, max_start)

        merged: dict[str, IndexDailyBar] = {}
        cursor_end = end_date
        for _ in range(24):  # 50건/호출 × 24 ≈ 1200거래일 안전장치(2년=~500거래일)
            params = {
                "fid_cond_mrkt_div_code": "U",
                "fid_input_iscd": index_code,
                "fid_input_date_1": effective_start,
                "fid_input_date_2": cursor_end,
                "fid_period_div_code": "D",
            }
            data = await self._client.get(API_PATHS["index_daily"], "index_daily", params=params)
            items = [i for i in data.get("output2", []) if i.get("stck_bsop_date")]
            if not items:
                break
            for item in items:
                merged[item["stck_bsop_date"]] = IndexDailyBar(
                    date=item.get("stck_bsop_date", ""),
                    close=float(item.get("bstp_nmix_prpr", 0) or 0),
                    open=float(item.get("bstp_nmix_oprc", 0) or 0),
                    high=float(item.get("bstp_nmix_hgpr", 0) or 0),
                    low=float(item.get("bstp_nmix_lwpr", 0) or 0),
                    volume=int(item.get("acml_vol", 0) or 0),
                )
            earliest = min(item["stck_bsop_date"] for item in items)
            if earliest <= effective_start:
                break
            next_end = (datetime.strptime(earliest, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
            if next_end >= cursor_end:  # 진행 없음 가드(무한루프 방지)
                break
            cursor_end = next_end
        return sorted(merged.values(), key=lambda d: d.date)

    # --- 순위분석 ---

    async def get_volume_rank(self, market: str = "J") -> list[RankItem]:
        """거래량 순위 조회 (상위 30종목)"""
        params = {
            "fid_cond_mrkt_div_code": market,
            "fid_cond_scr_div_code": "20171",
            "fid_input_iscd": "0000",
            "fid_div_cls_code": "0",
            "fid_blng_cls_code": "0",
            "fid_trgt_cls_code": "111111111",
            "fid_trgt_exls_cls_code": "0000000000",
            "fid_input_price_1": "",
            "fid_input_price_2": "",
            "fid_vol_cnt": "",
            "fid_input_date_1": "",
        }
        data = await self._client.get(API_PATHS["volume_rank"], "volume_rank", params=params)
        items = data.get("output", [])
        return [
            RankItem(
                stock_code=item.get("mksc_shrn_iscd", ""),
                stock_name=item.get("hts_kor_isnm", ""),
                current_price=int(item.get("stck_prpr", 0)),
                change_rate=float(item.get("prdy_ctrt", 0)),
                volume=int(item.get("acml_vol", 0)),
                prev_volume=int(item.get("prdy_vol", 0)),
                volume_change_rate=float(item.get("vol_inrt", 0)),
            )
            for item in items
            if item.get("mksc_shrn_iscd")
        ]

    async def get_change_rank(
        self,
        market: str = "J",
        is_upper: bool = True,
        count: int = 60,
    ) -> list[RankItem]:
        """등락률 순위 조회"""
        params = {
            "fid_cond_mrkt_div_code": market,
            "fid_cond_scr_div_code": "20170",
            "fid_input_iscd": "0000",
            "fid_rank_sort_cls_code": "0",
            "fid_input_cnt_1": str(count),
            "fid_prc_cls_code": "0",
            "fid_div_cls_code": "0",
            "fid_trgt_cls_code": "111111111",
            "fid_trgt_exls_cls_code": "0000000000",
            "fid_input_price_1": "0",
            "fid_input_price_2": "1000000",
            "fid_vol_cnt": "100000",
            "fid_rsfl_rate1": "0" if is_upper else "-30",
            "fid_rsfl_rate2": "30" if is_upper else "0",
        }
        data = await self._client.get(API_PATHS["change_rank"], "change_rank", params=params)
        items = data.get("output", [])
        # 등락률순위 API는 종목코드를 `stck_shrn_iscd`로 반환 (거래량순위는 `mksc_shrn_iscd`)
        return [
            RankItem(
                stock_code=item.get("stck_shrn_iscd") or item.get("mksc_shrn_iscd", ""),
                stock_name=item.get("hts_kor_isnm", ""),
                current_price=int(item.get("stck_prpr", 0)),
                change_rate=float(item.get("prdy_ctrt", 0)),
                volume=int(item.get("acml_vol", 0)),
                prev_volume=int(item.get("prdy_vol", 0)),
                volume_change_rate=float(item.get("vol_inrt", 0)),
            )
            for item in items
            if item.get("stck_shrn_iscd") or item.get("mksc_shrn_iscd")
        ]
