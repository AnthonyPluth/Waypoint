---
name: waypoint-deep-scan
description: How Waypoint's deep security scan is run and recorded (when it is due, the model and effort, where findings go because the repository is public, what the tracking issue records). Use when the "Deep security scan due" issue opens, when asked to run or record a deep scan, or when handling a scan finding.
---

# Deep security scans

The owner runs deep scans with the claude-security plugin by hand, in a local session. fleet's [deep-scan runbook](https://github.com/AnthonyPluth/fleet/blob/main/docs/deep-scan.md) is the procedure; what is Waypoint's own is this:

- **When:** each time the quarterly "Deep security scan due" issue opens (fleet's `deep-scan-due` workflow, adopted in `.github/workflows/deep-scan-due.yml`), and once more after the photos epic's security issues (PHOTOS-SOURCES, PHOTOS-API, PHOTOS-PROXY) merge. Close the reminder once the scan is recorded in it.
- **Model:** `claude-opus-5-5`, at high effort, from a fresh clone of `main`, as the runbook says.
- **Findings:** Waypoint is public, so a finding never goes into a public issue, nor into pull request text that describes the exploit. Each confirmed finding gets a draft security advisory (Security → Advisories → New draft advisory). Its fix goes through the advisory's private fork or, once the owner decides disclosure doesn't matter for that finding, a pull request with a neutral title labelled `security` (so it gets the "Second review").
- **Record:** in the tracking issue, only what the runbook's scan record lists (the revision stamp's file name, the effort, the counts by severity and the stamp's `verification.status`), nothing else from the report. The report directory is never committed.
- **First scan:** tracked in #503, which closes once the stamp's file name, the effort, the counts by severity and the stamp's `verification.status` are recorded there. Before closing it, retitle it to exactly "Deep security scan due", so the first reminder reads its record (fleet's workflow reads only closed issues with that title).
