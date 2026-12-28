"""TC-UNIT-05: proposed B13 pure budget boundary contract, including replies."""

import pytest

from tests.support.contracts import require_callable

pytestmark = pytest.mark.contract


@pytest.mark.parametrize(
    "budget", ["max_posts", "max_scrolls", "max_comments_per_post", "max_refresh_posts"]
)
def test_each_budget_stops_at_limit(budget: str) -> None:
    budget_stop_reason = require_callable(
        "fbcli.domain.crawl", "budget_stop_reason", tc_id="TC-UNIT-05", business_task="B13"
    )
    # A changed >= to > would wrongly admit a fourth unit of work.
    admitted = []
    for index in range(5):
        if budget_stop_reason(budget, 3, len(admitted)) is not None:
            break
        admitted.append(index)
    assert admitted == [0, 1, 2]
    assert budget_stop_reason(budget, 3, 2) is None
    assert budget_stop_reason(budget, 3, 3) == "STOP_BUDGET_REACHED"
    assert budget_stop_reason(budget, 3, 4) == "STOP_BUDGET_REACHED"


def test_replies_consume_the_same_per_post_comment_budget() -> None:
    budget_stop_reason = require_callable(
        "fbcli.domain.crawl", "budget_stop_reason", tc_id="TC-UNIT-05", business_task="B13"
    )
    assert budget_stop_reason("max_comments_per_post", 3, 1, replies=1) is None
    assert budget_stop_reason("max_comments_per_post", 3, 1, replies=2) == "STOP_BUDGET_REACHED"
    assert budget_stop_reason("max_comments_per_post", 3, 0, replies=3) == "STOP_BUDGET_REACHED"


def test_zero_optional_comment_budget_admits_no_comments() -> None:
    budget_stop_reason = require_callable(
        "fbcli.domain.crawl", "budget_stop_reason", tc_id="TC-UNIT-05", business_task="B13"
    )
    assert budget_stop_reason("max_comments_per_post", 0, 0) == "STOP_BUDGET_REACHED"


def test_comments_mode_rejects_zero_comment_budget() -> None:
    from fbcli.domain.errors import CommandError

    crawl_config = require_callable(
        "fbcli.domain.crawl", "CrawlConfig", tc_id="TC-UNIT-05", business_task="B13"
    )
    with pytest.raises((ValueError, CommandError)):
        crawl_config(mode="comments", group_ids=(), all_targets=True, max_comments_per_post=0)
