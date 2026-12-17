#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${GH_TOKEN:-}" ]]; then
  echo "COPILOT_GITHUB_TOKEN secret is not configured; skipping."
  exit 1
fi

ISSUE_LABELS=$(gh issue view "${ISSUE_NUMBER}" --repo "${REPO}" --json labels -q '.labels[].name')

TARGET_AGENT=""
while IFS= read -r label; do
  case "${label}" in
    intent:awaiting-reply)
      TARGET_AGENT="intent-specifier"
      break
      ;;
  esac
done <<< "${ISSUE_LABELS}"

if [[ -z "${TARGET_AGENT}" ]]; then
  echo "No awaiting-reply agent label found on issue #${ISSUE_NUMBER}; skipping."
  exit 0
fi

echo "Routing human reply on issue #${ISSUE_NUMBER} to agent '${TARGET_AGENT}'..."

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
    "custom_agent": "${TARGET_AGENT}",
    "custom_instructions": "Resume from the latest human reply on issue #${ISSUE_NUMBER}."
  }
}
EOF
