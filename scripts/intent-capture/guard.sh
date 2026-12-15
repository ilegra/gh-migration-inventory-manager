#!/usr/bin/env bash
set -euo pipefail

# Ignore bot comments to prevent infinite loops
if [[ "${ACTOR}" == "github-actions[bot]" || "${ACTOR}" == *"copilot"* ]]; then
  echo "run=false" >> "$GITHUB_OUTPUT"
  echo "Skipping bot actor: ${ACTOR}"
  exit 0
fi

if [[ "${EVENT_NAME}" == "issues" && "${ACTION}" == "opened" ]]; then
  echo "run=true" >> "$GITHUB_OUTPUT"
  exit 0
fi

if [[ "${EVENT_NAME}" == "issues" && "${ACTION}" == "labeled" ]]; then
  if [[ "${LABEL_NAME}" == "intent:capture" ]]; then
    echo "run=true" >> "$GITHUB_OUTPUT"
    exit 0
  fi
  echo "run=false" >> "$GITHUB_OUTPUT"
  echo "Ignoring label ${LABEL_NAME}"
  exit 0
fi

if [[ "${EVENT_NAME}" == "issue_comment" && "${ACTION}" == "created" ]]; then
  # Only resume when waiting on human clarification and not already locked
  if echo "${LABELS_JSON}" | grep -q "intent:locked"; then
    echo "run=false" >> "$GITHUB_OUTPUT"
    echo "Issue already intent:locked; ignoring comment."
    exit 0
  fi
  if echo "${LABELS_JSON}" | grep -q "intent:waiting-clarification"; then
    echo "run=true" >> "$GITHUB_OUTPUT"
    exit 0
  fi
  echo "run=false" >> "$GITHUB_OUTPUT"
  echo "Issue not in intent:waiting-clarification state."
  exit 0
fi

echo "run=false" >> "$GITHUB_OUTPUT"
