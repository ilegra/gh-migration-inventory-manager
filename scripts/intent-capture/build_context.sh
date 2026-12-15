#!/usr/bin/env bash
set -euo pipefail

# Collect recent comments for context
COMMENTS_JSON=$(gh issue view "${ISSUE_NUMBER}" --repo "${REPO}" --json comments)

STATE_CONTENT="null"
GROUNDING_CONTENT="null"
[[ -f "${INTENT_DIR}/state.json" ]] && STATE_CONTENT=$(cat "${INTENT_DIR}/state.json")
[[ -f "${INTENT_DIR}/grounding.md" ]] && GROUNDING_CONTENT=$(cat "${INTENT_DIR}/grounding.md")

cat <<EOF > /tmp/intent_prompt.txt
Execute the intent-capture workflow for GitHub Issue #${ISSUE_NUMBER} in repository ${REPO} on branch ${BRANCH}.
Write ALL artifacts strictly inside ${INTENT_DIR}/ (state.json, grounding.md, and intent.md ONLY when locked).

Context:
- event_name: ${EVENT_NAME}
- branch: ${BRANCH}
- default_branch: ${DEFAULT_BRANCH}
- branch_exists: ${BRANCH_EXISTS}
- issue_title: ${ISSUE_TITLE}
- issue_body:
${ISSUE_BODY}

- latest_comment:
  id: ${COMMENT_ID:-none}
  author: ${COMMENT_AUTHOR:-none}
  body: ${COMMENT_BODY:-none}

- all_issue_comments_json:
${COMMENTS_JSON}

- existing_state_json:
${STATE_CONTENT}

- existing_grounding_md:
${GROUNDING_CONTENT}

When finished, commit and push your changes in ${INTENT_DIR}/ to branch ${BRANCH}, reply to Issue #${ISSUE_NUMBER} via \`gh issue comment\`, and if locked, open a Pull Request against ${DEFAULT_BRANCH} referencing #${ISSUE_NUMBER}.
EOF
