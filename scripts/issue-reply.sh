#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${GH_TOKEN:-}" ]]; then
  echo "COPILOT_GITHUB_TOKEN secret is not configured; skipping."
  exit 1
fi

ISSUE_JSON=$(gh issue view "${ISSUE_NUMBER}" --repo "${REPO}" --json labels,body)
ISSUE_LABELS=$(python3 -c 'import json, sys; data = json.loads(sys.stdin.read()); print("\n".join(lbl["name"] for lbl in data.get("labels", [])))' <<< "${ISSUE_JSON}")

TARGET_AGENT=""
while IFS= read -r label; do
  case "${label}" in
    intent:awaiting-reply)
      TARGET_AGENT="intent-specifier"
      break
      ;;
    acceptance:awaiting-reply)
      TARGET_AGENT="acceptance-tester"
      break
      ;;
  esac
done <<< "${ISSUE_LABELS}"

if [[ -z "${TARGET_AGENT}" ]]; then
  echo "No awaiting-reply agent label found on issue #${ISSUE_NUMBER}; skipping."
  exit 0
fi

BASE_BRANCH=$(python3 -c '
import json, re, sys
data = json.loads(sys.stdin.read())
body = data.get("body") or ""
match = re.search(r"<!--\s*base-branch:\s*([^\s>]+)\s*-->", body)
print(match.group(1) if match else "main")
' <<< "${ISSUE_JSON}")

echo "Routing human reply on issue #${ISSUE_NUMBER} to agent '${TARGET_AGENT}' (base_branch='${BASE_BRANCH}')..."

gh api \
  --method DELETE \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  "/repos/${REPO}/issues/${ISSUE_NUMBER}/assignees" \
  --input - <<'EOF'
{
  "assignees": ["copilot-swe-agent[bot]"]
}
EOF

PAYLOAD=$(BASE_BRANCH="${BASE_BRANCH}" TARGET_AGENT="${TARGET_AGENT}" python3 -c '
import json, os
issue_number = os.environ["ISSUE_NUMBER"]
print(json.dumps({
    "assignees": ["copilot-swe-agent[bot]"],
    "agent_assignment": {
        "target_repo": os.environ["REPO"],
        "base_branch": os.environ["BASE_BRANCH"],
        "custom_agent": os.environ["TARGET_AGENT"],
        "custom_instructions": f"Resume from the latest human reply on issue #{issue_number}.",
    },
}))
')

gh api \
  --method POST \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  "/repos/${REPO}/issues/${ISSUE_NUMBER}/assignees" \
  --input - <<< "${PAYLOAD}"
