from app.worker.trading.strategy.free_issue.classifier import (
    is_free_issue,
    is_free_issue_withdrawal,
    is_original_filing,
)


class TestIsFreeIssue:
    def test_original_free_issue_decision(self):
        """무상증자결정 원공시는 진입 신호다."""
        assert is_free_issue("주요사항보고서(무상증자결정)")

    def test_trailing_whitespace_tolerated(self):
        """DART report_nm 의 트레일링 공백을 허용한다."""
        assert is_free_issue("주요사항보고서(무상증자결정)              ")

    def test_correction_refiling_excluded(self):
        """[기재정정] 재공시는 원공시가 아니므로 제외한다."""
        assert not is_free_issue("[기재정정]주요사항보고서(무상증자결정)")

    def test_attachment_refiling_excluded(self):
        """[첨부추가] 재공시도 제외한다."""
        assert not is_free_issue("[첨부추가]주요사항보고서(무상증자결정)")

    def test_mixed_paid_free_issue_excluded(self):
        """유무상증자(혼합)는 백테스트와 동일하게 제외한다."""
        assert not is_free_issue("주요사항보고서(유무상증자결정)")

    def test_paid_issue_excluded(self):
        """유상증자결정은 무상증자가 아니다."""
        assert not is_free_issue("주요사항보고서(유상증자결정)")

    def test_withdrawal_is_not_entry_signal(self):
        """철회 공시는 진입 신호가 아니다."""
        assert not is_free_issue("주요사항보고서(무상증자결정철회)")

    def test_unrelated_filing_excluded(self):
        assert not is_free_issue("단일판매ㆍ공급계약체결")


class TestWithdrawal:
    def test_withdrawal_original_detected(self):
        assert is_free_issue_withdrawal("주요사항보고서(무상증자결정철회)")

    def test_withdrawal_via_correction_detected(self):
        """정정공시 형태의 취소도 감지한다."""
        assert is_free_issue_withdrawal("[기재정정]주요사항보고서(무상증자결정취소)")

    def test_plain_decision_is_not_withdrawal(self):
        assert not is_free_issue_withdrawal("주요사항보고서(무상증자결정)")

    def test_unrelated_withdrawal_ignored(self):
        """유상증자 철회는 무상증자 이벤트가 아니다."""
        assert not is_free_issue_withdrawal("주요사항보고서(유상증자결정철회)")


class TestOriginalFiling:
    def test_bracket_prefix_is_not_original(self):
        assert not is_original_filing("[기재정정]주요사항보고서(무상증자결정)")

    def test_no_prefix_is_original(self):
        assert is_original_filing("주요사항보고서(무상증자결정)")
