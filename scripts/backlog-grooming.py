#!/usr/bin/env python3
"""List the open issues a backlog grooming session should look at.

    scripts/backlog-grooming.py             the questions, one line per issue
    scripts/backlog-grooming.py --digest    and a digest of each issue listed

Reads every open issue through `gh` and prints the ones CONTRIBUTING's
*Capturing* section asks about. It only reads, and a listed issue is a question
to answer, not a fault: a well understood issue needs no parent, for example.

The digest is what a session would otherwise look up issue by issue: labels,
dates, parent and children, the issues and PRs that mention it, and the start
of its body and of its latest comment.

Needs `gh`, logged in. Standard library only.
"""

import argparse
import datetime
import json
import re
import subprocess
import sys

# gh fills in {owner} and {repo} from the checkout it runs in, and --paginate
# fills in $endCursor for each page. Each body revision comes with its full
# text, so a page is kept small. The newest 100 revisions and comments cover
# the 30-day window for any issue seen so far.
QUERY = """
query($owner: String!, $repo: String!, $endCursor: String) {
  repository(owner: $owner, name: $repo) {
    issues(first: 20, after: $endCursor, states: OPEN) {
      pageInfo { hasNextPage endCursor }
      nodes {
        number title body createdAt updatedAt
        author { __typename }
        labels(first: 20) { nodes { name } }
        parent { number state title }
        subIssues(first: 50) { totalCount nodes { state } }
        comments(last: 100) { totalCount nodes { createdAt } }
        latest: comments(last: 1) { nodes { createdAt body } }
        userContentEdits(first: 100) { nodes { createdAt diff } }
        timelineItems(last: 10, itemTypes: [CROSS_REFERENCED_EVENT]) {
          nodes {
            ... on CrossReferencedEvent {
              source {
                ... on Issue { number title state }
                ... on PullRequest { number title state }
              }
            }
          }
        }
      }
    }
  }
}
"""

DONE_WHEN = re.compile(
    r"\bdone when\b|\bsuccess criteria\b|\bdefinition of done\b|\bcloses when\b|^#+ acceptance\b",
    re.IGNORECASE | re.MULTILINE,
)
LOOK_AGAIN = re.compile(r"\*\*Look again:\*\* (\S+)")
# A leaf's task list says what finishing it means, as a Done when would.
CHECKLIST = re.compile(r"^\s*[-*] \[[ xX]\] ", re.MULTILINE)
# `**Groomed:** 2026-12-02 no-done-when: <reason>` accepts one finding until the
# issue next changes, so a new edit or comment brings it back for review.
GROOMED = re.compile(r"\*\*Groomed:\*\* (\d{4}-\d\d-\d\d) (no-parent|no-done-when|busy)\b")
# An inbox collects one kind of capture on purpose. It states what it collects
# and the tripwire that retires it, and is looked at on a date.
INBOX_TERMS = {"Collects": re.compile(r"\*\*Collects:\*\* \S"), "Retires when": re.compile(r"\*\*Retires when:\*\* \S")}

# An issue turning into an inbox shows as activity in the last WINDOW_DAYS, and
# any one of these is enough. Calibrated on 2026-12-02 against how the backlog
# looked on 2026-11-20: together they picked up every issue that had become an
# inbox (#388, #420, #614, #620, #621, #648, #718), plus #402, which grew 1.6×
# in a single edit. A rewrite counts as growth only if the result is longer.
WINDOW_DAYS = 30
MANY_EDITS = 8
GROWTH = 1.5
ACTIVE_DAYS = 6

# Enough of a body or comment to say what it is about, without the whole text.
EXCERPT = 400
# The attribution line on Claude's posts says nothing about the issue.
ATTRIBUTION = re.compile(r"^🤖 \*Posted by Claude[^\n]*\n*")


def fetch_issues():
    """Read every open issue from GitHub.

    Returns:
        list[dict]: One GraphQL issue node per issue, as QUERY shapes it.

    Raises:
        subprocess.CalledProcessError: If `gh` fails.
    """
    command = ["gh", "api", "graphql", "--paginate", "-f", f"query={QUERY}"]
    command += ["-F", "owner={owner}", "-F", "repo={repo}"]
    command += ["--jq", ".data.repository.issues.nodes[]"]
    output = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout
    return [json.loads(line) for line in output.splitlines()]


def has_label(issue, name):
    """Say whether an issue carries a label."""
    return any(label["name"] == name for label in issue["labels"]["nodes"])


def is_work(issue):
    """Say whether an issue is work, not a record kept for later or a bot's page."""
    from_bot = (issue["author"] or {}).get("__typename") == "Bot"
    return not (from_bot or has_label(issue, "exploratory") or has_label(issue, "observation"))


def is_parent(issue):
    """Say whether an issue has sub-issues, open or closed."""
    return issue["subIssues"]["totalCount"] > 0


def activity(issue, today):
    """Measure how an issue changed over the last WINDOW_DAYS.

    GitHub lists the issue's first version as a revision too, once the body has
    been edited at all, so the earliest revision is the starting text when the
    issue is younger than the window.

    Args:
        issue (dict): One issue, as `fetch_issues` returns it.
        today (datetime.date): The last day of the window.

    Returns:
        tuple[int, float, int]: Body edits in the window, how many times longer
        the body is than at the window's start, and the number of days with an
        edit or a comment.
    """
    start = (today - datetime.timedelta(days=WINDOW_DAYS)).isoformat()
    revisions = sorted(issue["userContentEdits"]["nodes"], key=lambda revision: revision["createdAt"])
    before = [revision for revision in revisions if revision["createdAt"] < start]
    starting_text = (before or revisions or [{"diff": issue["body"]}])[-1 if before else 0]["diff"] or ""
    edits = [r for r in revisions if r["createdAt"] >= start and r["createdAt"] != issue["createdAt"]]
    touched = revisions + issue["comments"]["nodes"]
    days = {item["createdAt"][:10] for item in touched if item["createdAt"] >= start}
    return len(edits), len(issue["body"]) / max(len(starting_text), 1), len(days)


def last_change(issue):
    """The date of the issue's newest body edit or comment, as YYYY-MM-DD, or '' if none."""
    touched = issue["userContentEdits"]["nodes"] + issue["comments"]["nodes"]
    return max((item["createdAt"][:10] for item in touched), default="")


def accepted(issue):
    """The checks a `**Groomed:**` line accepts, for as long as the issue hasn't changed since.

    Args:
        issue (dict): One issue, as `fetch_issues` returns it.

    Returns:
        set[str]: The check names still accepted: `no-parent`, `no-done-when` or `busy`.
    """
    changed = last_change(issue)
    return {check for date, check in GROOMED.findall(issue["body"]) if changed <= date}


def says_when_done(issue):
    """Say whether an issue states when it is finished: in words, or, for a leaf, as a task list."""
    return bool(DONE_WHEN.search(issue["body"]) or (not is_parent(issue) and CHECKLIST.search(issue["body"])))


def look_again_problem(issue, today):
    """Say why an issue's look-again date needs attention.

    Args:
        issue (dict): One issue, as `fetch_issues` returns it.
        today (datetime.date): The date to compare with.

    Returns:
        str | None: The reason, or None when nothing needs attention.
    """
    found = LOOK_AGAIN.search(issue["body"])
    if not found:
        needs_one = has_label(issue, "observation") or has_label(issue, "inbox")
        return "no look-again date" if needs_one else None
    try:
        date = datetime.date.fromisoformat(found[1])
    except ValueError:
        return f"look-again date {found[1]!r} isn't YYYY-MM-DD"
    return f"look-again date {date} has passed" if date < today else None


def groom(issues, today):
    """Sort issues into the questions a grooming session asks.

    Args:
        issues (list[dict]): Open issues, as `fetch_issues` returns them.
        today (datetime.date): The date look-again dates are compared with.

    Returns:
        dict[str, list[tuple[dict, str]]]: For each question, the issues it is
        asked of, each with a short detail that may be empty.
    """
    questions = {
        "Its parent is closed: move it or close it": [],
        "No parent and no children: does it need a project?": [],
        "Doesn't say when it is done": [],
        f"Busy in the last {WINDOW_DAYS} days: has it become an inbox?": [],
        "An inbox without its terms": [],
        "Look again": [],
    }
    closed_parent, orphan, no_done, busy, inbox_terms, look_again = questions.values()
    for issue in sorted(issues, key=lambda issue: issue["number"]):
        if problem := look_again_problem(issue, today):
            look_again.append((issue, problem))
        if not is_work(issue):
            continue
        parent = issue["parent"]
        if parent and parent["state"] == "CLOSED":
            closed_parent.append((issue, f"was under #{parent['number']}"))
        if has_label(issue, "inbox"):
            # An inbox is busy and open-ended by design; what it owes is its terms.
            if missing := [term for term, pattern in INBOX_TERMS.items() if not pattern.search(issue["body"])]:
                inbox_terms.append((issue, "missing " + " and ".join(missing)))
            continue
        skip = accepted(issue)
        if not parent and not is_parent(issue) and "no-parent" not in skip:
            orphan.append((issue, ""))
        if not says_when_done(issue) and "no-done-when" not in skip:
            no_done.append((issue, "parent" if is_parent(issue) else ""))
        edits, growth, days = activity(issue, today)
        busy_now = edits >= MANY_EDITS or growth >= GROWTH or days >= ACTIVE_DAYS
        if busy_now and "busy" not in skip:
            busy.append((issue, f"{edits} edits, {growth:.1f}× as long, active on {days} days"))
    return questions


def excerpt(text):
    """Shorten a body or comment to one line of about EXCERPT characters."""
    flat = " ".join(ATTRIBUTION.sub("", text or "").split())
    return flat if len(flat) <= EXCERPT else flat[:EXCERPT].rsplit(" ", 1)[0] + " …"


def digest(issue):
    """Describe one issue in a few lines, so it needn't be looked up.

    Args:
        issue (dict): One issue, as `fetch_issues` returns it.

    Returns:
        list[str]: Markdown lines, starting with the issue's heading.
    """
    labels = ", ".join(label["name"] for label in issue["labels"]["nodes"]) or "no labels"
    comments = issue["comments"]["totalCount"]
    lines = [
        f"### #{issue['number']} {issue['title']}\n",
        f"{labels} · opened {issue['createdAt'][:10]} · last change {issue['updatedAt'][:10]} · {comments} comments",
    ]
    if parent := issue["parent"]:
        lines.append(f"- Parent: #{parent['number']} {parent['title']} ({parent['state'].lower()})")
    if children := issue["subIssues"]["nodes"]:
        still_open = sum(child["state"] == "OPEN" for child in children)
        lines.append(f"- Children: {still_open} of {issue['subIssues']['totalCount']} open")
    sources = [item["source"] for item in issue["timelineItems"]["nodes"] if item.get("source")]
    if sources:
        mentions = "; ".join(f"#{s['number']} {s['title']} ({s['state'].lower()})" for s in sources)
        lines.append(f"- Mentioned by: {mentions}")
    lines.append(f"- Starts: {excerpt(issue['body'])}")
    if latest := issue["latest"]["nodes"]:
        lines.append(f"- Latest comment, {latest[0]['createdAt'][:10]}: {excerpt(latest[0]['body'])}")
    return [*lines, ""]


def report(questions, with_digest=False):
    """Format the questions as Markdown.

    Args:
        questions (dict): What `groom` returns.
        with_digest (bool): Also describe each issue listed, once each.

    Returns:
        str: The report, with a section for each question that has any issues.
    """
    lines = []
    for question, found in questions.items():
        if not found:
            continue
        lines.append(f"## {question} ({len(found)})\n")
        for issue, detail in found:
            lines.append(f"- #{issue['number']} {issue['title']}" + (f" ({detail})" if detail else ""))
        lines.append("")
    if not lines:
        return "Nothing to groom.\n"
    if with_digest:
        listed = {issue["number"]: issue for found in questions.values() for issue, _ in found}
        lines.append(f"## Digest ({len(listed)})\n")
        for number in sorted(listed):
            lines += digest(listed[number])
    return "\n".join(lines)


def main(argv=None):
    """Print the report.

    Args:
        argv (list[str] | None): The command-line arguments, for tests.

    Returns:
        int: The exit status, non-zero when GitHub couldn't be read.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--digest", action="store_true", help="also describe each issue listed")
    args = parser.parse_args(argv)
    try:
        issues = fetch_issues()
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"✗ Couldn't read the issues: {exc}", file=sys.stderr)
        return 1
    print(report(groom(issues, datetime.date.today()), with_digest=args.digest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
