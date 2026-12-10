# Exercise the deployed reporting step with a read-only fixture and a fake GitHub CLI.
set -euo pipefail

step=$(ruby -ryaml -e '
  steps = YAML.load_file(ARGV.fetch(0)).fetch("jobs").fetch("alert").fetch("steps")
  puts steps.find { |s| s["name"] == "Report the failed run" }.fetch("run")
' .github/workflows/live-s3-recovery.yml)

export GITHUB_REPOSITORY=example/lab GITHUB_RUN_ID=124 GITHUB_RUN_NUMBER=2 GITHUB_RUN_ATTEMPT=1
export GITHUB_SERVER_URL=https://github.com GITHUB_SHA=example GITHUB_EVENT_NAME=workflow_dispatch
export ALERT_TEST=waitlist-order
gh() {
  case "$1 $2 $3" in
    "api --paginate --slurp")
      cat <<'JSON'
[[{"number":12,"state":"open","comments":0,"body":"Failed restore\n\nRun details\n\n<!-- live-s3-recovery-run=123 -->\n"}]]
JSON
      ;;
    "issue comment 12")
      grep -Fx -- "<!-- live-s3-recovery-run=124 -->" "$RUNNER_TEMP/recovery-failure.md"
      ;;
    *)
      echo "Unexpected GitHub CLI call: $*" >&2
      return 1
      ;;
  esac
}
export -f gh
result=$(bash -c "$step")
[[ "$result" == "<!-- live-s3-recovery-run=124 -->" ]]
