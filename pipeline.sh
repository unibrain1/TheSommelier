#!/usr/bin/env bash
set -euo pipefail
# Shared pipeline logic — sourced by fetch.sh and fetch_docker.sh
# Expects: working directory set to project root, env vars already loaded

log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"; }
# An error goes to stderr, so a log reader can split it from progress lines.
log_err() { log "$@" >&2; }

# A degraded step logs a warning and the run goes on. The success ping counts
# and lists the warnings, so a green ping does not hide a degraded run.
# A string, not an array: bash 3.2 (macOS) fails on an empty array under set -u.
WARNINGS=0
WARNING_TEXT=""
# The events for status.json (scripts/run_status.py), one line each:
# <feature> TAB <ok|warning|failed> TAB <text>. The feature "-" is a run-level
# warning. Each text is fixed in this script or is a settings check line,
# which holds no value (settings.check_lines). So no secret goes into the file.
EVENTS=""
mark() {
  EVENTS+="$1"$'\t'"$2"$'\t'"${3:-}"$'\n'
}
# $1 = text, $2 = an optional feature. run_status.py puts each warning in the
# run-level list, and a feature warning also in the row of the feature when
# the feature is on.
add_warning() {
  WARNINGS=$((WARNINGS + 1))
  WARNING_TEXT+=$'\n'"- $1"
  mark "${2:--}" warning "$1"
}
warn() {
  add_warning "WARNING: $*"
  log "WARNING: $*"
}
# $1 = feature.
warn_feature() {
  local feature=$1
  shift
  add_warning "WARNING: $*" "${feature}"
  log "WARNING: $*"
}
# The result of a step that exits 0, 3 (partial) or other (failed), and goes on.
# $1 = feature, $2 = exit code, $3 = text for exit 3, $4 = text for the others.
step_result() {
  case $2 in
    0) mark "$1" ok ;;
    3) warn_feature "$1" "$3" ;;
    *) warn_feature "$1" "$4" ;;
  esac
}

# The fail ping names the step. Each name is fixed text, so no secret goes
# into the ping. A step that warns and goes on shows only after a crash or a
# signal, because its own failures do not stop the run.
STEP="settings"

# Send failure ping on any non-zero exit. EXIT, not ERR: each step stops the
# run with an explicit `exit 1`, and an explicit exit does not fire ERR.
ping_on_failure() {
  local rc=$?
  if [[ ${rc} -ne 0 ]]; then
    # Before the ping, and with ||, so that a failed write still sends the ping.
    # The events go on stdin, not in argv. STEP is fixed text.
    printf '%s' "${EVENTS}" | python3 scripts/run_status.py failed "${STEP}" \
      || log_err "ERROR: Status file write failed"
    python3 scripts/healthcheck.py fail "Pipeline failed at step: ${STEP}. Check container logs for details."
  fi
}
trap ping_on_failure EXIT
# Without these traps, a signal runs the EXIT trap with $? = 0, so a sync
# stopped by `kill` or Ctrl-C writes no status and sends no ping. Bash runs the
# trap only when the current foreground step ends. `docker compose down`
# signals only PID 1 (entrypoint.sh), so it does not reach this script.
trap 'exit 143' TERM
trap 'exit 130' INT

# --- OLD PUBLIC DIGEST ---
# An earlier version wrote the digest, which holds bottle locations, to the
# public folder. This runs before the settings check, so a sync that fails
# there or later removes it too.
OLD_SITE_DIR=$(python3 scripts/settings.py get site_dir)
rm -f "${OLD_SITE_DIR}/digest.json" "${OLD_SITE_DIR}/digest.html" \
  "${OLD_SITE_DIR}/digest.json.tmp" "${OLD_SITE_DIR}/digest.html.tmp"

# --- SETTINGS ---
log "==> Checking settings..."
# The settings check writes its warnings and errors to stderr. Keep that text,
# print it again, and count the WARNING: lines. No settings line holds a value
# (settings.check_lines).
SETTINGS_RC=0
{ SETTINGS_ERR=$(python3 scripts/settings.py check 2>&1 >&3) || SETTINGS_RC=$?; } 3>&1
if [[ -n "${SETTINGS_ERR}" ]]; then
  printf '%s\n' "${SETTINGS_ERR}" >&2
fi
while IFS= read -r line; do
  if [[ "${line}" == WARNING:* ]]; then
    add_warning "${line}"
  fi
done <<< "${SETTINGS_ERR}"
[[ ${SETTINGS_RC} -eq 0 ]] || { log_err "ERROR: Settings check failed"; exit 1; }
DATA_DIR=$(python3 scripts/settings.py get data_dir)
SITE_DIR=$(python3 scripts/settings.py get site_dir)
mkdir -p "${DATA_DIR}" "${SITE_DIR}"
# A run that was killed in the publish step, the cellar.json or insights.json step,
# publish_ha_json or run_status.py leaves a temporary file in SITE_DIR. One
# killed in generate_digest.py leaves it in DATA_DIR.
rm -f "${SITE_DIR}"/.plan.json.* "${SITE_DIR}"/.pairing_suggestions.json.* \
  "${SITE_DIR}"/.thisweek.json.* "${SITE_DIR}"/.today.json.* "${SITE_DIR}"/.status.json.* \
  "${SITE_DIR}"/.cellar.json.* "${SITE_DIR}"/.insights.json.* \
  "${DATA_DIR}/digest.json.tmp" "${DATA_DIR}/digest.html.tmp"

# --- FETCH (scripted) ---
CURL_TIMEOUTS=(--connect-timeout 15 --max-time 300)

# A secret goes to curl in a config on stdin, not in argv, where `ps` shows
# it. Only builtins (printf, parameter expansion) touch it, so no child process
# gets it as an argument. A quoted config value reads \\ and \" as escapes.
# A line break would end the config line. settings.py check stops the run when
# USERNAME or PASSWORD holds one. It treats a calendar URL with one as not
# valid, so the menu is off and there is no fetch.
curl_quote() { local v=${1//\\/\\\\}; printf '"%s"' "${v//\"/\\\"}"; }

# $1 = Table value, $2 = output file, $3 = an optional extra query parameter.
# curl URL-encodes User and Password, so a value is plain text, not encoded.
ct_fetch() {
  local extra=""
  [[ -n "${3:-}" ]] && extra="data = \"$3\""$'\n'
  # -S logs the cause of a failure (DNS, timeout, HTTP code). The message names
  # the host, not the query, so no secret goes into the log.
  printf 'url = "https://www.cellartracker.com/xlquery.asp"\nget\ndata = "Format=tab"\ndata = "Table=%s"\n%sdata-urlencode = %s\ndata-urlencode = %s\n' \
    "$1" "${extra}" "$(curl_quote "User=${USERNAME}")" "$(curl_quote "Password=${PASSWORD}")" \
    | curl -sSf "${CURL_TIMEOUTS[@]}" -K - -o "$2" || return
  # CellarTracker rejects a login with HTTP 200, so -f does not catch it. A
  # real export starts with a tab-separated header, and a note in it can quote
  # this text. LC_ALL=C because the exports are latin-1.
  if LC_ALL=C grep -q 'not logged into CellarTracker' "$2" && ! head -n 1 "$2" | LC_ALL=C grep -q $'\t'; then
    # The message goes first, so a failed rm cannot hide the cause.
    log_err "ERROR: CellarTracker rejected the login — check USERNAME and PASSWORD"
    # A later step must not read the page as data.
    rm -f "$2"
    return 1
  fi
}

STEP="fetch"
MENU_ON=0
MENU_FETCH_LOG="" MENU_DOWNLOAD_LOG="" MENU_PARSE_LOG=""
if python3 scripts/settings.py enabled menu; then
  MENU_ON=1
  MENU_FETCH_LOG=", and menu" MENU_DOWNLOAD_LOG=" + menu calendar" MENU_PARSE_LOG=" and menu"
fi

log "==> Fetching inventory, notes, food tags${MENU_FETCH_LOG}..."
ct_fetch Inventory "${DATA_DIR}/inventory.tsv" "Location=1" &
PID_CT=$!

ct_fetch Notes "${DATA_DIR}/notes.tsv" &
PID_NOTES=$!

ct_fetch FoodTags "${DATA_DIR}/foodtags.tsv" &
PID_FOOD=$!

ct_fetch Consumed "${DATA_DIR}/consumed.tsv" &
PID_CONSUMED=$!

# The publish step uses this file only when it is from this run.
rm -f "${DATA_DIR}/bottles.tsv"
ct_fetch Bottles "${DATA_DIR}/bottles.tsv" &
PID_BOTTLES=$!

if [[ ${MENU_ON} -eq 1 ]]; then
  # The URL is a secret, so it goes on stdin too. globoff: curl must not read
  # {} or [] in the URL as a glob.
  printf 'url = %s\ngloboff\n' "$(curl_quote "${GOOGLE_CALENDAR_ICS_URL}")" \
    | curl -sSf "${CURL_TIMEOUTS[@]}" -K - -o "${DATA_DIR}/menu.ics" &
  PID_CAL=$!
else
  # Files from an earlier run would give pairings for a menu that is gone. A
  # lost setting (a typo, a dropped env_file line) would remove the menu with
  # only an info line in the log, so a removal of published pairings warns.
  if [[ -f "${SITE_DIR}/pairing_suggestions.json" ]]; then
    warn "menu feature is off — removing the pairings of an earlier run"
  fi
  rm -f "${DATA_DIR}/menu.ics" "${DATA_DIR}/menu.json" "${DATA_DIR}/pairing_suggestions.json" "${SITE_DIR}/pairing_suggestions.json"
  log "    Skipping menu calendar — menu feature is off"
fi

wait $PID_CT || { log_err "ERROR: CellarTracker inventory fetch failed"; exit 1; }
wait $PID_NOTES || warn "CellarTracker notes fetch failed — continuing without notes"
wait $PID_FOOD || warn "CellarTracker food tags fetch failed — continuing without food tags"
wait $PID_CONSUMED || warn "CellarTracker consumed fetch failed — continuing without consumed data"
wait $PID_BOTTLES || {
  # A download that stopped can leave a partial file.
  rm -f "${DATA_DIR}/bottles.tsv"
  warn "CellarTracker bottles fetch failed — continuing without Cellar Insights data"
}
if [[ ${MENU_ON} -eq 1 ]]; then
  wait "$PID_CAL" || { mark menu failed; log_err "ERROR: Google Calendar fetch failed — check GOOGLE_CALENDAR_ICS_URL"; exit 1; }
fi

LINES=$(wc -l < "${DATA_DIR}/inventory.tsv" | tr -d ' ')
log "    Downloaded $((LINES - 1)) bottles + notes + food tags + consumed${MENU_DOWNLOAD_LOG}"

# --- PARSE (scripted) ---
STEP="parse"
log "==> Parsing inventory${MENU_PARSE_LOG}..."
python3 scripts/parse_inventory.py "${DATA_DIR}/inventory.tsv" > "${DATA_DIR}/inventory.json" &
PID_INV=$!

if [[ ${MENU_ON} -eq 1 ]]; then
  python3 scripts/parse_menu.py "${DATA_DIR}/menu.ics" > "${DATA_DIR}/menu.json" &
  PID_MENU=$!
fi

if [[ -s "${DATA_DIR}/consumed.tsv" ]]; then
  python3 scripts/parse_consumed.py "${DATA_DIR}/consumed.tsv" > "${DATA_DIR}/consumed.json" &
  PID_CONSUMED_PARSE=$!
fi

wait $PID_INV || { log_err "ERROR: Inventory parse failed"; exit 1; }
if [[ ${MENU_ON} -eq 1 ]]; then
  wait "$PID_MENU" || { mark menu failed; log_err "ERROR: Menu parse failed"; exit 1; }
fi
if [[ -n "${PID_CONSUMED_PARSE:-}" ]]; then
  wait "$PID_CONSUMED_PARSE" || warn "Consumed parse failed — continuing without consumed data"
fi

# --- RECORD HISTORY (scripted) ---
# The exports show only the cellar of today, so each run saves it.
STEP="history"
python3 scripts/record_history.py "${DATA_DIR}/inventory.json" "${DATA_DIR}/history.db" \
  || warn "Cellar history was not recorded"

# --- FETCH COMMUNITY NOTES (RSS) ---
STEP="community notes"
if python3 scripts/settings.py enabled community_notes; then
  log "==> Fetching community tasting notes (RSS)..."
  # Exit 3: some feed items are skipped. Exit 4: the cache is corrupt, and the
  # script keeps the file. The operator must repair or delete it, so the
  # warning says so. Each other non-zero code is a failed fetch.
  COMMUNITY_RC=0
  python3 scripts/fetch_community_notes.py "${DATA_DIR}/community_notes.json" || COMMUNITY_RC=$?
  if [[ ${COMMUNITY_RC} -eq 4 ]]; then
    warn_feature community_notes \
      "Community notes cache is corrupt — repair or delete community_notes.json"
  else
    step_result community_notes "${COMMUNITY_RC}" \
      "Community notes incomplete — some feed items skipped" \
      "Community notes fetch failed — continuing without community notes"
  fi
else
  log "    Skipping community notes — community notes feature is off"
  # The plan step reads a cache from an earlier run also with the feature off.
  # Without this check, a bad cache shows only in the log.
  COMMUNITY_RC=0
  python3 scripts/fetch_community_notes.py --check "${DATA_DIR}/community_notes.json" || COMMUNITY_RC=$?
  case ${COMMUNITY_RC} in
    0) ;;
    4) warn "Community notes cache is corrupt — repair or delete community_notes.json" ;;
    5) warn "Community notes cache could not be read — check the file permissions and the data mount" ;;
    *) warn "Community notes cache check failed — check the container logs" ;;
  esac
fi

# --- GENERATE PLAN to staging (scripted — rules-based) ---
# Build new plan in DATA_DIR first, only publish to SITE_DIR when the run completes
STEP="plan"
log "==> Generating plan..."
# Exit 3: the plan is written, but the live plan was bad. generate_plan.py
# names the cause.
PLAN_RC=0
python3 scripts/generate_plan.py "${DATA_DIR}/inventory.json" "${DATA_DIR}/plan.json" || PLAN_RC=$?
if [[ ${PLAN_RC} -eq 3 ]]; then
  warn "Plan generation could not use the previous plan — changelog history or reused notes lost"
elif [[ ${PLAN_RC} -ne 0 ]]; then
  log_err "ERROR: Plan generation failed"
  exit 1
fi

# --- GENERATE NOTES (LLM — Claude Code CLI, augmented with CT notes) ---
STEP="notes"
CLAUDE_ON=0
python3 scripts/settings.py enabled claude && CLAUDE_ON=1
if [[ ${CLAUDE_ON} -eq 0 ]]; then
  log "    Skipping note generation — Claude feature is off"
elif ! command -v claude &> /dev/null; then
  # The feature is on, so the operator expects notes.
  warn_feature claude "Skipping note generation — claude CLI not available"
else
  log "==> Generating tasting notes (Claude)..."
  # Exit 3: some weeks have no note. generate_notes.py names them.
  NOTES_RC=0
  python3 scripts/generate_notes.py "${DATA_DIR}/plan.json" "${DATA_DIR}/notes.tsv" "${DATA_DIR}/foodtags.tsv" "${DATA_DIR}/community_notes.json" "${DATA_DIR}/inventory.json" || NOTES_RC=$?
  step_result claude "${NOTES_RC}" \
    "Note generation incomplete — some new weeks have no note" \
    "Note generation failed — new weeks have no note"
fi

# --- COMPARE & PAIR (scripted) ---
STEP="compare"
log "==> Comparing inventory vs plan..."
python3 scripts/compare.py "${DATA_DIR}/inventory.json" "${DATA_DIR}/plan.json" > "${DATA_DIR}/report.json" || { log_err "ERROR: Compare failed"; exit 1; }

# --- ENRICH MENU (LLM — Claude Code CLI) ---
# With the menu off there is no menu.json, so enrichment and pairing have no
# input. The fetch step logs the skip line.
if [[ ${MENU_ON} -eq 1 ]]; then
  STEP="menu enrichment"
  if [[ ${CLAUDE_ON} -eq 0 ]]; then
    log "    Skipping menu enrichment — Claude feature is off"
  elif ! command -v claude &> /dev/null; then
    warn_feature claude "Skipping menu enrichment — claude CLI not available"
  else
    log "==> Enriching menu entries (Claude)..."
    # Exit 3: some menu entries are not enriched. enrich_menu.py counts them.
    ENRICH_RC=0
    python3 scripts/enrich_menu.py "${DATA_DIR}/menu.json" "${DATA_DIR}/menu_enriched.json" "${DATA_DIR}/menu_enriched_full.json" || ENRICH_RC=$?
    step_result claude "${ENRICH_RC}" \
      "Menu enrichment incomplete — some meals use keyword matching only" \
      "Menu enrichment failed — some or all meals use keyword matching only"
  fi

  STEP="pairing"
  log "==> Generating pairing suggestions..."
  python3 scripts/pairing.py "${DATA_DIR}/menu.json" "${DATA_DIR}/plan.json" "${DATA_DIR}/inventory.json" "${DATA_DIR}/menu_enriched_full.json" > "${DATA_DIR}/pairing_suggestions.json" || { log_err "ERROR: Pairing failed"; exit 1; }
  mark menu ok
fi

# --- PUBLISH atomically (site always has the plan of a complete run) ---
# The public copy has no bottle location. Both copies are made before either is
# published, and plan.json is published last. So a failed copy stops the run,
# and the old published plan stays.
PLAN_TMP=""
PAIRING_TMP=""
# $1 = file name.
publish_failed() {
  rm -f "${PLAN_TMP}" "${PAIRING_TMP}"
  log_err "Cannot make the public copy of $1"
  log_err "ERROR: Publish failed"
  exit 1
}
# $1 = file name in DATA_DIR, $2 = temporary file in SITE_DIR.
stage_public() {
  python3 scripts/public_json.py "${DATA_DIR}/$1" > "$2" && chmod 644 "$2"
}

STEP="publish"
log "==> Publishing to ${SITE_DIR}..."
if ! PLAN_TMP=$(mktemp "${SITE_DIR}/.plan.json.XXXXXX") \
  || ! stage_public plan.json "${PLAN_TMP}"; then
  publish_failed plan.json
fi
if [[ ${MENU_ON} -eq 1 ]]; then
  if ! PAIRING_TMP=$(mktemp "${SITE_DIR}/.pairing_suggestions.json.XXXXXX") \
    || ! stage_public pairing_suggestions.json "${PAIRING_TMP}" \
    || ! mv -f "${PAIRING_TMP}" "${SITE_DIR}/pairing_suggestions.json"; then
    publish_failed pairing_suggestions.json
  fi
fi
# container_health.py reads the mtime of the published plan.json as the time of
# the last complete run. Do not use cp -p or touch -r: they keep the old mtime.
mv -f "${PLAN_TMP}" "${SITE_DIR}/plan.json" || publish_failed plan.json
cp "${DATA_DIR}/report.json" "${SITE_DIR}/report.json"
# Without cellar.json, a page shows a dash or says that the data is not available.
# An old file would show wrong counts next to the new plan, so a failure removes it.
CELLAR_TMP=$(mktemp "${SITE_DIR}/.cellar.json.XXXXXX")
if python3 scripts/page_data.py "${DATA_DIR}/inventory.json" "${DATA_DIR}/plan.json" > "${CELLAR_TMP}"; then
  # mktemp creates mode 0600, and the web server user must read the file.
  chmod 644 "${CELLAR_TMP}"
  mv -f "${CELLAR_TMP}" "${SITE_DIR}/cellar.json"
else
  rm -f "${CELLAR_TMP}" "${SITE_DIR}/cellar.json"
  warn "Cellar page data failed — removed cellar.json"
fi
# A failed fetch removes bottles.tsv and warns there, so this step adds no
# warning for a missing file.
if [[ -f "${DATA_DIR}/bottles.tsv" ]]; then
  INSIGHTS_TMP=$(mktemp "${SITE_DIR}/.insights.json.XXXXXX")
  if python3 scripts/insights_data.py "${DATA_DIR}/bottles.tsv" "${DATA_DIR}/inventory.tsv" > "${INSIGHTS_TMP}"; then
    chmod 644 "${INSIGHTS_TMP}"
    mv -f "${INSIGHTS_TMP}" "${SITE_DIR}/insights.json"
  else
    rm -f "${INSIGHTS_TMP}" "${SITE_DIR}/insights.json"
    warn "Cellar Insights data failed — removed insights.json"
  fi
else
  rm -f "${SITE_DIR}/insights.json"
fi

# --- HOME ASSISTANT JSON (Home Assistant pulls it with a REST sensor) ---
# A script that fails must not leave an empty or partial file at the public URL.
# On failure the published file is removed, so the sensor gets a 404 and shows
# unavailable. The move is atomic because the temporary file is in SITE_DIR.
# $1 = script, $2 = input file, $3 = name of the published file.
publish_ha_json() {
  local tmp rc=0
  tmp=$(mktemp "${SITE_DIR}/.$3.XXXXXX")
  python3 "scripts/$1" "$2" > "${tmp}" || rc=$?
  if [[ ${rc} -eq 0 ]]; then
    # mktemp creates mode 0600, and the web server user must read the file.
    chmod 644 "${tmp}"
    mv -f "${tmp}" "${SITE_DIR}/$3"
    mark home_assistant ok
  else
    rm -f "${tmp}" "${SITE_DIR}/$3"
    warn_feature home_assistant "$1 failed (exit ${rc}) — removed $3"
  fi
}

STEP="home assistant"
if python3 scripts/settings.py enabled home_assistant; then
  log "==> Generating Home Assistant JSON..."
  # The inputs are the public copies, so the output has no bottle location.
  publish_ha_json thisweek.py "${SITE_DIR}/plan.json" thisweek.json
  publish_ha_json today.py "${SITE_DIR}/pairing_suggestions.json" today.json
else
  # A copy from an earlier run would look current to a sensor that still polls.
  rm -f "${SITE_DIR}/thisweek.json" "${SITE_DIR}/today.json"
  log "    Skipping Home Assistant JSON — HA_ENABLED is not true"
fi

# --- GENERATE DIGEST ---
STEP="digest"
log "==> Generating morning digest..."
# Exit 2 (nothing to send) is a good run. run_status.py gives an off digest
# the result off.
DIGEST_RC=0
python3 scripts/generate_digest.py || DIGEST_RC=$?
if [[ ${DIGEST_RC} -eq 0 ]]; then
  mark digest ok
elif [[ ${DIGEST_RC} -eq 2 ]]; then
  log "    Digest: nothing to send (routine day)"
  mark digest ok
else
  warn_feature digest "Digest generation failed"
fi

# A failed status write shows only in the success ping, because status.json was not written.
printf '%s' "${EVENTS}" | python3 scripts/run_status.py complete || warn "Status file write failed"

log "==> Sync complete."

# --- HEALTHCHECK PING (success) ---
BOTTLES=$(python3 -c "import json, sys; d=json.load(open(sys.argv[1])); print(d['summary']['inventory_total_bottles'])" "${DATA_DIR}/report.json" 2>/dev/null || echo "?")
PLANNED=$(python3 -c "import json, sys; d=json.load(open(sys.argv[1])); print(len(d['allWeeks']))" "${DATA_DIR}/plan.json" 2>/dev/null || echo "?")
# The wrapper that sources this file runs more commands after this point. A
# failure there must not send a fail ping after the success ping.
trap - EXIT
python3 scripts/healthcheck.py success "Pipeline completed successfully.

Bottles: ${BOTTLES}
Weeks planned: ${PLANNED}
Warnings: ${WARNINGS}${WARNING_TEXT}
Time: $(date '+%Y-%m-%d %H:%M:%S')"
