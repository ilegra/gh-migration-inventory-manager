#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${GH_TOKEN}" ]]; then
  echo "COPILOT_GITHUB_TOKEN secret is not configured; skipping."
  exit 1
fi

GROUNDING_PATH=".intent/issue-${ISSUE_NUMBER}/grounding.md"
INTENT_PATH=".intent/issue-${ISSUE_NUMBER}/intent.md"

ACTIVE_PR=$(gh pr list --repo "${REPO}" --state open --limit 50 --json number,headRefName \
  -q '.[] | select(.headRefName | startswith("copilot/")) | .number')

MATCHED_PR=""
for PR_NUM in ${ACTIVE_PR}; do
  FILES=$(gh pr diff "${PR_NUM}" --repo "${REPO}" --name-only || true)
  if echo "${FILES}" | grep -qxF "${GROUNDING_PATH}" && ! echo "${FILES}" | grep -qxF "${INTENT_PATH}"; then
    MATCHED_PR="${PR_NUM}"
    break
  fi
done

if [[ -z "${MATCHED_PR}" ]]; then
  echo "No active open copilot/ PR with ${GROUNDING_PATH} found for issue #${ISSUE_NUMBER}; skipping."
  exit 0
fi

echo "Found active intent-specifier PR #${MATCHED_PR} for issue #${ISSUE_NUMBER}. Re-assigning Copilot..."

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

gh api \
  --method POST \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  "/repos/${REPO}/issues/${ISSUE_NUMBER}/assignees" \
  --input - <<EOF
{
  "assignees": ["copilot-swe-agent[bot]"],
  "agent_assignment": {
    "target_repo": "${REPO}",
    "base_branch": "main",
    "custom_agent": "intent-specifier",
    "custom_instructions": "Resume from the latest human reply on issue #${ISSUE_NUMBER}."
  }
}
EOF
