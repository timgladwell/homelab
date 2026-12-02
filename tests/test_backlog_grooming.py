"""scripts/backlog-grooming.py — which issues each grooming question picks up.

Only the rules are tested. Reading GitHub is one `gh` call with no logic of its
own, and is checked by running the script.
"""

import datetime
import subprocess
import unittest
from unittest import mock

from loader import load

grooming = load("scripts/backlog-grooming.py")

TODAY = datetime.date(2026, 12, 1)


def make_issue(number=1, **overrides):
    """Build one issue that no question picks up, apart from the overrides."""
    issue = {
        "number": number,
        "title": f"Issue {number}",
        "body": "## Done when\n\nIt works.",
        "author": {"__typename": "User"},
        "labels": {"nodes": []},
        "parent": {"number": 99, "state": "OPEN", "title": "A project"},
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": "2026-11-20T00:00:00Z",
        "subIssues": {"totalCount": 0, "nodes": []},
        "comments": {"totalCount": 0, "nodes": []},
        "latest": {"nodes": []},
        "userContentEdits": {"nodes": []},
        "timelineItems": {"nodes": []},
    }
    return issue | overrides


def on(day, **fields):
    """Build a revision or comment made at noon on a day of TODAY's month."""
    return {"createdAt": f"2026-{day}T12:00:00Z"} | fields


def labelled(name):
    """Build the `labels` field for one label."""
    return {"nodes": [{"name": name}]}


def picked(issue):
    """Return {question's first words: detail} for the questions that pick up an issue."""
    questions = grooming.groom([issue], TODAY)
    return {q.split(":")[0]: found[0][1] for q, found in questions.items() if found}


class Work(unittest.TestCase):
    def test_a_well_formed_child_raises_no_question(self):
        self.assertEqual(picked(make_issue()), {})

    def test_no_parent_and_no_children(self):
        self.assertIn("No parent and no children", picked(make_issue(parent=None)))

    def test_a_parent_needs_no_parent(self):
        self.assertEqual(picked(make_issue(parent=None, subIssues={"totalCount": 2})), {})

    def test_a_closed_parent_is_named_and_isnt_also_an_orphan(self):
        found = picked(make_issue(parent={"number": 520, "state": "CLOSED"}))
        self.assertEqual(found, {"Its parent is closed": "was under #520"})

    def test_done_when_is_found_in_any_form(self):
        forms = (
            "**Done when:** x",
            "## Success criteria",
            "Definition of done: x",
            "It closes when x",
            "y\n## Acceptance",
        )
        for text in forms:
            with self.subTest(text):
                self.assertEqual(picked(make_issue(body=text)), {})

    def test_no_done_when(self):
        self.assertIn("Doesn't say when it is done", picked(make_issue(body="Work.")))

    def test_an_empty_body(self):
        self.assertIn("Doesn't say when it is done", picked(make_issue(body="")))

    def test_a_leafs_task_list_says_when_it_is_done(self):
        for item in ("- [ ] Do it", "* [x] Done it", "  - [X] Nested"):
            with self.subTest(item):
                self.assertEqual(picked(make_issue(body=f"Work.\n\n{item}")), {})

    def test_a_parents_task_list_does_not(self):
        parent = make_issue(parent=None, subIssues={"totalCount": 1}, body="- [ ] Child")
        self.assertIn("Doesn't say when it is done", picked(parent))

    def test_a_task_list_needs_its_brackets(self):
        self.assertIn("Doesn't say when it is done", picked(make_issue(body="- [link](x)")))


class Groomed(unittest.TestCase):
    """A `**Groomed:**` line accepts one check until the issue next changes."""

    def found(self, line, **overrides):
        return picked(make_issue(parent=None, body=f"Work.\n\n{line}", **overrides))

    def test_accepts_only_the_check_it_names(self):
        found = self.found("**Groomed:** 2026-12-01 no-done-when: the title says it all")
        self.assertNotIn("Doesn't say when it is done", found)
        self.assertIn("No parent and no children", found)

    def test_one_line_per_check(self):
        lines = "**Groomed:** 2026-12-01 no-done-when: x\n**Groomed:** 2026-12-01 no-parent: y"
        self.assertEqual(self.found(lines), {})

    def test_a_change_after_the_date_brings_it_back(self):
        later = {"nodes": [on("12-01"), {"createdAt": "2026-12-02T08:00:00Z"}]}
        found = self.found("**Groomed:** 2026-12-01 no-done-when: x", comments=later)
        self.assertIn("Doesn't say when it is done", found)

    def test_the_edit_that_adds_the_line_on_the_same_day_does_not(self):
        edits = {"nodes": [on("12-01", diff="Work.")]}
        found = self.found("**Groomed:** 2026-12-01 no-done-when: x", userContentEdits=edits)
        self.assertNotIn("Doesn't say when it is done", found)

    def test_busy_can_be_accepted(self):
        comments = {"nodes": [on(f"11-{day:02}") for day in range(2, 9)]}
        body = "Done when: x\n**Groomed:** 2026-11-30 busy: a running investigation"
        busy = make_issue(body=body, comments=comments)
        self.assertNotIn("Busy in the last 30 days", picked(busy))

    def test_an_unknown_check_name_accepts_nothing(self):
        self.assertIn("Doesn't say when it is done", self.found("**Groomed:** 2026-12-01 everything: x"))


class Inbox(unittest.TestCase):
    TERMS = "**Collects:** alert gaps\n**Retires when:** an alert is one PR\n**Look again:** 2027-01-15"

    def found(self, body, **overrides):
        return picked(make_issue(parent=None, labels=labelled("inbox"), body=body, **overrides))

    def test_an_inbox_with_its_terms_raises_no_question_however_busy(self):
        comments = {"nodes": [on(f"11-{day:02}") for day in range(2, 20)]}
        self.assertEqual(self.found(self.TERMS, comments=comments), {})

    def test_missing_terms_are_named(self):
        found = self.found("**Look again:** 2027-01-15")
        self.assertEqual(found, {"An inbox without its terms": "missing Collects and Retires when"})

    def test_an_inbox_needs_a_look_again_date(self):
        found = self.found("**Collects:** x\n**Retires when:** y")
        self.assertEqual(found, {"Look again": "no look-again date"})

    def test_its_date_passing_is_asked(self):
        found = self.found(self.TERMS.replace("2027-01-15", "2026-11-30"))
        self.assertEqual(found, {"Look again": "look-again date 2026-11-30 has passed"})


class Busy(unittest.TestCase):
    """TODAY is 2026-12-01, so the 30-day window starts on 2026-11-01."""

    def busy(self, **overrides):
        return picked(make_issue(**overrides)).get("Busy in the last 30 days")

    def test_quiet_raises_no_question(self):
        edits = [on("11-20", diff="Done when: x"), on("11-21", diff="Done when: y")]
        self.assertIsNone(self.busy(body="Done when: y", userContentEdits={"nodes": edits}))

    def test_many_edits_alone(self):
        body = "Done when: x"
        edits = [on("11-20", diff=body)] * grooming.MANY_EDITS
        self.assertEqual(
            self.busy(body=body, userContentEdits={"nodes": edits}), "8 edits, 1.0× as long, active on 1 days"
        )

    def test_growth_alone_is_measured_from_the_window_start(self):
        body = "Done when: " + "x" * 30
        edits = [on("10-01", diff="x" * 1000), on("10-20", diff="Done when: x" + "y" * 8), on("11-20", diff=body)]
        self.assertEqual(
            self.busy(body=body, userContentEdits={"nodes": edits}), "1 edits, 2.0× as long, active on 1 days"
        )

    def test_a_shorter_rewrite_is_not_growth(self):
        edits = [on("10-20", diff="x" * 5000), on("11-20", diff="Done when: x")]
        self.assertIsNone(self.busy(userContentEdits={"nodes": edits}))

    def test_active_days_alone_count_comments_and_edits(self):
        comments = [on(f"11-{day:02}") for day in range(2, 2 + grooming.ACTIVE_DAYS)]
        self.assertEqual(self.busy(comments={"nodes": comments}), "0 edits, 1.0× as long, active on 6 days")

    def test_activity_before_the_window_is_ignored(self):
        comments = [on(f"10-{day:02}") for day in range(1, 20)]
        self.assertIsNone(self.busy(comments={"nodes": comments}))

    def test_a_new_issues_first_version_is_where_growth_starts_and_isnt_an_edit(self):
        created = "2026-11-20T12:00:00Z"
        body = "Done when: " + "x" * 30
        edits = [{"createdAt": created, "diff": "Done when: x"}, on("11-21", diff=body)]
        found = self.busy(body=body, createdAt=created, userContentEdits={"nodes": edits})
        self.assertEqual(found, "1 edits, 3.4× as long, active on 2 days")

    def test_a_leaf_can_be_an_inbox_too(self):
        comments = [on(f"11-{day:02}") for day in range(2, 9)]
        self.assertIsNotNone(self.busy(subIssues={"totalCount": 0}, comments={"nodes": comments}))


class NotWork(unittest.TestCase):
    def test_records_and_bot_pages_are_left_out(self):
        bare = {"body": "**Look again:** 2027-01-01", "parent": None}
        for overrides in (
            {"labels": labelled("exploratory")},
            {"labels": labelled("observation")},
            {"author": {"__typename": "Bot"}},
        ):
            with self.subTest(overrides):
                self.assertEqual(picked(make_issue(**bare, **overrides)), {})

    def test_a_deleted_author_counts_as_a_person(self):
        self.assertIn("No parent and no children", picked(make_issue(parent=None, author=None)))


class LookAgain(unittest.TestCase):
    def found(self, body, **overrides):
        return picked(make_issue(body="Done when: x\n" + body, **overrides)).get("Look again")

    def test_a_passed_date(self):
        self.assertEqual(self.found("**Look again:** 2026-11-30"), "look-again date 2026-11-30 has passed")

    def test_today_and_later_have_not_passed(self):
        self.assertIsNone(self.found("**Look again:** 2026-12-01"))
        self.assertIsNone(self.found("**Look again:** 2026-12-31"))

    def test_a_date_that_cant_be_read_is_reported(self):
        self.assertIn("isn't YYYY-MM-DD", self.found("**Look again:** soon"))

    def test_an_observation_needs_one_and_work_does_not(self):
        self.assertEqual(self.found("", labels=labelled("observation")), "no look-again date")
        self.assertIsNone(self.found(""))


class Report(unittest.TestCase):
    def test_lists_issues_under_their_question_and_skips_empty_ones(self):
        text = grooming.report(grooming.groom([make_issue(7, parent=None)], TODAY))
        self.assertIn("## No parent and no children: does it need a project? (1)\n\n- #7 Issue 7\n", text)
        self.assertNotIn("Look again", text)

    def test_nothing_to_groom(self):
        self.assertEqual(grooming.report(grooming.groom([], TODAY)), "Nothing to groom.\n")

    def test_gh_failing_is_not_reported_as_nothing_to_groom(self):
        error = subprocess.CalledProcessError(1, "gh")
        with mock.patch.object(grooming, "fetch_issues", side_effect=error), mock.patch("builtins.print") as printed:
            self.assertEqual(grooming.main([]), 1)
        self.assertNotIn("Nothing to groom", str(printed.mock_calls))


class Digest(unittest.TestCase):
    def test_says_what_would_otherwise_be_looked_up(self):
        issue = make_issue(
            7,
            labels=labelled("quick"),
            subIssues={"totalCount": 3, "nodes": [{"state": "OPEN"}, {"state": "CLOSED"}, {"state": "OPEN"}]},
            comments={"totalCount": 4, "nodes": []},
            latest={"nodes": [{"createdAt": "2026-11-30T09:00:00Z", "body": "Still\n\nhappening."}]},
            timelineItems={"nodes": [{"source": {"number": 12, "title": "A fix", "state": "MERGED"}}, {}]},
        )
        self.assertEqual(
            grooming.digest(issue),
            [
                "### #7 Issue 7\n",
                "quick · opened 2026-01-01 · last change 2026-11-20 · 4 comments",
                "- Parent: #99 A project (open)",
                "- Children: 2 of 3 open",
                "- Mentioned by: #12 A fix (merged)",
                "- Starts: ## Done when It works.",
                "- Latest comment, 2026-11-30: Still happening.",
                "",
            ],
        )

    def test_leaves_out_what_an_issue_doesnt_have(self):
        lines = grooming.digest(make_issue(parent=None))
        self.assertEqual(lines[1], "no labels · opened 2026-01-01 · last change 2026-11-20 · 0 comments")
        self.assertFalse(any(line.startswith(("- Parent", "- Children", "- Mentioned", "- Latest")) for line in lines))

    def test_excerpts_drop_the_attribution_and_stop_at_a_word(self):
        text = "🤖 *Posted by Claude via @timgladwell's account.*\n\n" + "word " * 200
        short = grooming.excerpt(text)
        self.assertTrue(short.startswith("word word"))
        self.assertTrue(short.endswith("word …"))
        self.assertLessEqual(len(short), grooming.EXCERPT + 2)

    def test_each_listed_issue_is_described_once(self):
        issue = make_issue(5, parent=None, body="No criteria.")
        text = grooming.report(grooming.groom([issue], TODAY), with_digest=True)
        self.assertEqual(text.count("- #5 Issue 5"), 2)
        self.assertEqual(text.count("### #5 Issue 5"), 1)
        self.assertIn("## Digest (1)", text)

    def test_no_digest_unless_asked(self):
        text = grooming.report(grooming.groom([make_issue(5, parent=None)], TODAY))
        self.assertNotIn("Digest", text)


if __name__ == "__main__":
    unittest.main()
