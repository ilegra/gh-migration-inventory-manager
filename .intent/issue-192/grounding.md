# Grounding for issue #192

- Issue: “Support Github as source origin”; no issue comments were present.
- Objective: add GitHub as a source platform for migration inventory discovery.
- Rationale: migrations may move repositories between GitHub organizations or enterprises, and the inventory manager should collect origin information from GitHub.
- Constraints/non-goals: preserve the existing inventory workflow and schemas unless clarified; implementation details are not specified.
- Codebase: README.md describes source repository discovery from SVN and Bitbucket; CLI documentation lists those scrapers and their repository, topology, and policy capabilities. GitHub URL parsing in Jenkins SCM resolution does not provide GitHub source discovery. The request aligns with the documented discovery purpose and is not an identified breaking change.
- Pre-lock checks: open issue #187 is unrelated. Open draft PR #193, “[WIP] Add support for GitHub as source origin,” is linked to #192 and explicitly implements the same request, so overlap must be clarified. The issue's phrase “same information” does not establish whether GitHub support means repository inventory only or also topology and branch policies. Bug reproducibility is not applicable.
- Clarification sent: none yet.
- Blocking questions: confirm whether #193 is the intended implementation for this issue or whether #192 has distinct scope; specify which GitHub discovery data categories are required.
