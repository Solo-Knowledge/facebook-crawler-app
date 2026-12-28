from fbcli.cli.shell.profile_flow import (
    filter_items,
    generate_headless_command,
    paginate_items,
    toggle_selection,
)


def test_paginate_items():
    items = list(range(25))
    page1 = paginate_items(items, page=1, page_size=10)
    assert len(page1) == 10
    assert page1[0] == 0
    assert page1[9] == 9

    page3 = paginate_items(items, page=3, page_size=10)
    assert len(page3) == 5
    assert page3[0] == 20


def test_filter_items():
    groups = ["fb-tech-talk", "dev-ops-vn", "python-vn", "reactjs-hanoi"]
    result = filter_items(groups, query="vn")
    assert result == ["dev-ops-vn", "python-vn"]


def test_toggle_selection():
    selected = {"group_1", "group_2"}
    toggle_selection(selected, "group_3")
    assert "group_3" in selected
    toggle_selection(selected, "group_1")
    assert "group_1" not in selected


def test_generate_headless_command():
    cmd = generate_headless_command(
        group="10928374",
        max_posts=100,
        subcommand="discover",
    )
    assert cmd == "fbcli crawl discover --group 10928374 --max-posts 100"


def test_generate_headless_command_all_targets():
    cmd = generate_headless_command(
        all_targets=True,
        subcommand="run",
    )
    assert cmd == "fbcli crawl run --all"
