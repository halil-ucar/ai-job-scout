#!/usr/bin/env bash
# Excerpt from the private production repo (as of 2026-07) — for illustration only.
# livecheck.sh — "A" engine: hard liveness check for job postings.
# Deterministic, ~0 model tokens. Run on the shortlist URL list.
#
# Usage:   bash livecheck.sh urls.txt           # one URL per line ('#' comments ok)
#          bash livecheck.sh < urls.txt
# Output (TSV): STATUS  HTTP  VALID_THROUGH  FINAL_URL
#
# STATUS:
#   LIVE      HTTP 200/206 and no "no longer available" marker  -> apply
#   DEAD      HTTP 404/410                                       -> drop
#   SOFT-DEAD HTTP 200 but page says filled/expired/unavailable  -> drop
#   AMBIG     HTTP 403/429 (bot wall) OR a NOFETCH host (never requested) -> "B" WebSearch
#   BLOCKED   curl exit 56 / HTTP 000 = egress policy denied     -> needs net-open env
#   UNKNOWN   anything else
#
# POLITENESS / ToS: hosts in NOFETCH (LinkedIn, Indeed, Stepstone, Xing) are large
# commercial aggregators whose ToS forbid automated access and which actively bot-wall.
# We DO NOT request them directly — they are reported AMBIG without any HTTP call and
# their liveness is resolved via WebSearch (engine B). A small DELAY (default 1s) is
# inserted between real requests to stay gentle. Direct-employer/ATS pages (join,
# personio, softgarden, and other direct-employer/ATS sites) and lenient/open
# boards (arbeitnow, remoterocketship, get-in-it, bebee, ...) are still checked directly.
# robots.txt is NOT parsed (single low-rate liveness probe); add a host to NOFETCH to skip.
#
# ENVIRONMENT: needs an egress network policy that allows the job hosts.
# In the current locked Claude-Code-on-web env every host returns BLOCKED.
# Re-run where outbound HTTPS to the boards is permitted (see README).

CA="${CCR_CA:-/root/.ccr/ca-bundle.crt}"
PX="${HTTPS_PROXY:-}"
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
# soft-404 markers (DE + EN), case-insensitive
MARKERS='nicht mehr verfügbar|nicht mehr verfuegbar|stelle ist besetzt|position has been filled|no longer available|wurde deaktiviert|anzeige ist abgelaufen|diese position ist nicht mehr|job (has )?expired|stellenangebot wurde geschlossen|not found|seite nicht gefunden'
# Hosts we deliberately never fetch directly (strict anti-automation ToS + bot-walls);
# reported AMBIG and resolved via WebSearch. Matches the host suffix, e.g. de.linkedin.com.
NOFETCH="${LIVECHECK_NOFETCH:-(^|\.)(linkedin\.com|indeed\.com|stepstone\.de|xing\.com)$}"
# politeness delay (seconds) between real network requests; set 0 to disable
DELAY="${LIVECHECK_DELAY:-1}"

proxyargs=()
[ -n "$PX" ] && proxyargs=(-x "$PX")
[ -f "$CA" ] && proxyargs+=(--cacert "$CA")

check() {
  local url="$1" host code ec body vt status refnr enc bacode
  # 0) NOFETCH hosts: never request directly (ToS / bot-wall) -> AMBIG, resolve via WebSearch
  host=$(printf '%s' "$url" | sed -E 's#^[a-zA-Z]+://([^/]+).*#\1#')
  if printf '%s' "$host" | grep -qiE "$NOFETCH"; then
    printf "AMBIG\t-\t-\t%s\n" "$url"; return
  fi
  # 0b) Arbeitsagentur jobdetail pages are a JS app (an HTTP probe is meaningless), but the SAME
  #     public API that fetch_apis.py uses verifies the posting HARD by its refnr:
  #     pc/v4/jobdetails/<base64(refnr)> -> 200 = LIVE, 404 (STELLENANGEBOT_NICHT_GEFUNDEN) = DEAD.
  #     (Endpoint verified live 2026-07-06 with live + dead + bogus refnrs.) This makes BA postings
  #     match-eligible: engine-A LIVE via direct. refnr may contain '/' (e.g. 13319-879976/1_..-S),
  #     so capture up to ?/# and percent-encode the base64 (+ / =) for the URL path.
  if printf '%s' "$url" | grep -qiE '^https?://(www\.)?arbeitsagentur\.de/jobsuche/jobdetail/'; then
    refnr=$(printf '%s' "$url" | sed -E 's#^[a-zA-Z]+://[^/]+/jobsuche/jobdetail/([^?\#]+).*#\1#')
    if [ -n "$refnr" ] && [ "$refnr" != "$url" ]; then
      enc=$(printf '%s' "$refnr" | base64 | tr -d '\n' | sed 's/+/%2B/g; s#/#%2F#g; s/=/%3D/g')
      bacode=$(curl -sS -A "$UA" "${proxyargs[@]}" -m 20 -H "X-API-Key: jobboerse-jobsuche" \
        -o /dev/null -w "%{http_code}" \
        "https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v4/jobdetails/$enc" 2>/dev/null)
      [ "${DELAY:-0}" != "0" ] && sleep "$DELAY"
      case "$bacode" in
        200) printf "LIVE\t%s\t-\t%s\n" "$bacode" "$url"; return;;
        404) printf "DEAD\t%s\t-\t%s\n" "$bacode" "$url"; return;;
        000) printf "BLOCKED\t000\t-\t%s\n" "$url"; return;;
        *) : ;;  # 403/5xx/... -> fall through to the normal HTTP probe below (asymmetric-safe)
      esac
    fi
  fi
  # 1) cheap status probe (range-GET = works where HEAD 405s)
  code=$(curl -sS -L -r 0-0 -A "$UA" "${proxyargs[@]}" -m 25 -o /dev/null \
              -w "%{http_code}" "$url" 2>/dev/null); ec=$?
  [ "${DELAY:-0}" != "0" ] && sleep "$DELAY"
  if [ "$ec" = "56" ] || [ "$code" = "000" ]; then
    printf "BLOCKED\t000\t-\t%s\n" "$url"; return
  fi
  case "$code" in
    404|410) printf "DEAD\t%s\t-\t%s\n" "$code" "$url"; return;;
    403|429) printf "AMBIG\t%s\t-\t%s\n" "$code" "$url"; return;;
    200|206)
      # 2) pull a slice of the body for soft-404 + validThrough; also capture the EFFECTIVE
      #    url after redirects (dead postings on many ATS redirect to the careers overview
      #    with HTTP 200 — invisible to a status/marker check; the redirect-to-overview lesson)
      tmpb=$(mktemp)
      eff=$(curl -sS -L -A "$UA" "${proxyargs[@]}" -m 30 --max-filesize 600000 -o "$tmpb" -w "%{url_effective}" "$url" 2>/dev/null)
      body=$(cat "$tmpb" 2>/dev/null); rm -f "$tmpb"
      vt=$(printf '%s' "$body" | grep -oiE '"validThrough"[[:space:]]*:[[:space:]]*"[^"]+"' | head -1 | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}([T ][0-9:]+)?')
      [ -z "$vt" ] && vt="-"
      # NOTE: some ATS (notably join.com) embed an i18n "no longer available" string on
      # EVERY page incl. live ones, which false-positives the soft-404 markers. A positive
      # live signal ("status":"ONLINE", or JobPosting JSON-LD) overrides the marker.
      if printf '%s' "$body" | grep -qiE '"status"[[:space:]]*:[[:space:]]*"ONLINE"'; then
        status="LIVE"
      elif printf '%s' "$body" | grep -qiE "$MARKERS"; then
        status="SOFT-DEAD"
      else
        status="LIVE"
      fi
      # 3) redirect-collapse guard: a posting URL that redirected to a much SHALLOWER path
      #    (careers root / overview) cannot be confirmed live -> AMBIG (asymmetric-safe:
      #    AMBIG never closes anything in the sweep and blocks match-eligibility for new finds)
      if [ "$status" = "LIVE" ] && [ -n "$eff" ]; then
        in_n=$(printf '%s' "$url" | sed -E 's#^[a-zA-Z]+://[^/]+##; s#[?\#].*##' | awk -F/ '{c=0; for(i=1;i<=NF;i++) if($i!="") c++; print c}')
        ef_n=$(printf '%s' "$eff" | sed -E 's#^[a-zA-Z]+://[^/]+##; s#[?\#].*##' | awk -F/ '{c=0; for(i=1;i<=NF;i++) if($i!="") c++; print c}')
        if [ "$in_n" -ge 2 ] && [ $((in_n - ef_n)) -ge 2 ]; then
          status="AMBIG"
        fi
      fi
      printf "%s\t%s\t%s\t%s\n" "$status" "$code" "$vt" "$url"; return;;
    *) printf "UNKNOWN\t%s\t-\t%s\n" "$code" "$url"; return;;
  esac
}

src="${1:-/dev/stdin}"
while IFS= read -r line; do
  line="${line%%#*}"; line="$(printf '%s' "$line" | tr -d '[:space:]')"
  [ -z "$line" ] && continue
  check "$line"
done < "$src"
