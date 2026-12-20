#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PID_FILE="${ROOT_DIR}/.pids"
LOG_DIR="${ROOT_DIR}/logs"

mkdir -p "${LOG_DIR}"

# ANSI Colors
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

get_service_pid() {
    local svc="$1"
    if [ -f "${PID_FILE}" ]; then
        grep "^${svc}:" "${PID_FILE}" 2>/dev/null | tail -n 1 | cut -d':' -f2 || true
    fi
}

is_service_running() {
    local svc="$1"
    local pid
    pid="$(get_service_pid "$svc")"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        return 0
    fi
    return 1
}

set_service_pid() {
    local svc="$1"
    local pid="$2"
    local tmp_file="${PID_FILE}.tmp"
    if [ -f "${PID_FILE}" ]; then
        grep -v "^${svc}:" "${PID_FILE}" > "${tmp_file}" 2>/dev/null || true
        mv "${tmp_file}" "${PID_FILE}"
    fi
    echo "${svc}:${pid}:$(date +%s)" >> "${PID_FILE}"
}

remove_service_pid() {
    local svc="$1"
    local tmp_file="${PID_FILE}.tmp"
    if [ -f "${PID_FILE}" ]; then
        grep -v "^${svc}:" "${PID_FILE}" > "${tmp_file}" 2>/dev/null || true
        mv "${tmp_file}" "${PID_FILE}"
    fi
}

cleanup_stale_pids() {
    if [ ! -f "${PID_FILE}" ]; then
        return
    fi
    local tmp_file="${PID_FILE}.tmp"
    touch "${tmp_file}"
    while IFS=':' read -r svc pid ts || [ -n "$svc" ]; do
        [ -z "$svc" ] && continue
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            echo "${svc}:${pid}:${ts}" >> "${tmp_file}"
        fi
    done < "${PID_FILE}"
    mv "${tmp_file}" "${PID_FILE}"
}

status_badge() {
    local svc="$1"
    if is_service_running "$svc"; then
        local pid
        pid="$(get_service_pid "$svc")"
        echo -e "${GREEN}[RUNNING - PID ${pid}]${NC}"
    else
        echo -e "${DIM}[STOPPED]${NC}"
    fi
}

start_background_service() {
    local svc="$1"
    local name="$2"
    local script="$3"
    local log_file="${LOG_DIR}/${svc}.log"

    if is_service_running "$svc"; then
        local pid
        pid="$(get_service_pid "$svc")"
        echo -e "${YELLOW}[!] ${name} is already running (PID: ${pid}).${NC}"
        echo -e "    Log file: ${log_file}"
        return
    fi

    echo -e "${CYAN}[*] Starting ${name}...${NC}"
    cd "${ROOT_DIR}"
    nohup "${SCRIPT_DIR}/${script}" > "${log_file}" 2>&1 &
    local new_pid=$!
    set_service_pid "$svc" "$new_pid"
    sleep 1

    if kill -0 "$new_pid" 2>/dev/null; then
        echo -e "${GREEN}[✓] ${name} started successfully!${NC}"
        echo -e "    PID:      ${BOLD}${new_pid}${NC}"
        echo -e "    Logs:     ${log_file}"
    else
        echo -e "${RED}[✗] Failed to start ${name}. Check logs at: ${log_file}${NC}"
        remove_service_pid "$svc"
        tail -n 10 "${log_file}" 2>/dev/null || true
    fi
}

start_infra() {
    echo -e "${CYAN}[*] Starting Docker Compose infrastructure (ClickHouse)...${NC}"
    if ! "${SCRIPT_DIR}/run-infra.sh"; then
        echo -e "${RED}[✗] Failed to start Docker Compose infrastructure (is Docker running?).${NC}"
    fi
}

start_livekit() {
    if ! command -v livekit-server &> /dev/null; then
        echo -e "${RED}[✗] livekit-server not found in PATH.${NC}"
        echo -e "    Install via Homebrew: brew install livekit-cli livekit"
        return
    fi
    start_background_service "livekit" "LiveKit SFU Server" "run-livekit.sh"
}

run_tests() {
    echo -e "${CYAN}=====================================================${NC}"
    echo -e "${BOLD} Running Prism Full Test Suite${NC}"
    echo -e "${CYAN}=====================================================${NC}"
    if ! "${SCRIPT_DIR}/run-tests.sh"; then
        echo -e "${RED}[✗] Test suite exited with failures.${NC}"
    fi
}

stop_all() {
    echo -e "${YELLOW}[*] Stopping all tracked services...${NC}"
    cleanup_stale_pids

    if [ -f "${PID_FILE}" ]; then
        while IFS=':' read -r svc pid ts || [ -n "$svc" ]; do
            [ -z "$svc" ] && continue
            if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
                echo -e "    Stopping ${svc} (PID ${pid})..."
                kill -15 "$pid" 2>/dev/null || true
            fi
        done < "${PID_FILE}"
        sleep 1
        # Force kill any lingering
        while IFS=':' read -r svc pid ts || [ -n "$svc" ]; do
            [ -z "$svc" ] && continue
            if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
                kill -9 "$pid" 2>/dev/null || true
            fi
        done < "${PID_FILE}"
        rm -f "${PID_FILE}"
    fi

    # Also invoke standard stop-all script for docker containers and process search
    "${SCRIPT_DIR}/stop-all.sh"
    echo -e "${GREEN}[✓] All services stopped successfully.${NC}"
}

show_status() {
    cleanup_stale_pids
    echo -e "${BOLD}Current Service Status & PIDs:${NC}"
    echo -e "  PID File: ${DIM}${PID_FILE}${NC}"
    echo -e "--------------------------------------------------------"
    printf "  %-32s %s\n" "1. Go Edge Gateway (:8080)" "$(status_badge "gateway")"
    printf "  %-32s %s\n" "2. Web Token Server & UI (:3000)" "$(status_badge "web")"
    printf "  %-32s %s\n" "3. Voice Agent Worker" "$(status_badge "agent")"
    printf "  %-32s %s\n" "5. LiveKit SFU (:7880)" "$(status_badge "livekit")"
    echo -e "--------------------------------------------------------"
    if [ -f "${PID_FILE}" ] && [ -s "${PID_FILE}" ]; then
        echo -e "${DIM}Active PID registrations:${NC}"
        while IFS=':' read -r svc pid ts || [ -n "$svc" ]; do
            [ -z "$svc" ] && continue
            echo -e "  • ${svc} -> PID ${pid} (started at $(date -r "$ts" "+%H:%M:%S" 2>/dev/null || echo "$ts"))"
        done < "${PID_FILE}"
    else
        echo -e "${DIM}No services actively tracked in .pids${NC}"
    fi
}

print_menu() {
    cleanup_stale_pids
    clear 2>/dev/null || true
    echo -e "${CYAN}======================================================================${NC}"
    echo -e "${BOLD}             PRISM MULTIMODAL SERVICE CONTROLLER                      ${NC}"
    echo -e " Working Dir: ${DIM}${ROOT_DIR}${NC}"
    echo -e " PID File:    ${DIM}${PID_FILE}${NC}"
    echo -e "${CYAN}======================================================================${NC}"
    echo ""
    echo -e " ${BOLD}SERVICES:${NC}"
    echo -e "   ${BOLD}1)${NC} Start Go Edge Gateway                  $(status_badge "gateway")"
    echo -e "   ${BOLD}2)${NC} Start WebRTC Token Server & UI Harness $(status_badge "web")"
    echo -e "   ${BOLD}3)${NC} Start LiveKit Voice Agent Worker       $(status_badge "agent")"
    echo -e "   ${BOLD}4)${NC} Start Infrastructure (Docker Compose: ClickHouse)"
    echo -e "   ${BOLD}5)${NC} Start LiveKit SFU Server               $(status_badge "livekit")"
    echo ""
    echo -e " ${BOLD}MANAGEMENT & TELEMETRY:${NC}"
    echo -e "   ${BOLD}S)${NC} Show Detailed Service Status & Active PIDs"
    echo -e "   ${BOLD}L)${NC} Tail Service Logs"
    echo -e "   ${BOLD}T)${NC} Run Test Suite (All Go + Python Unit Tests)"
    echo -e "   ${BOLD}X)${NC} Stop All Servers"
    echo -e "   ${BOLD}Q)${NC} Quit"
    echo ""
    echo -e "${CYAN}----------------------------------------------------------------------${NC}"
}

tail_logs() {
    echo ""
    echo "Choose log to view:"
    echo "1) gateway.log"
    echo "2) web.log"
    echo "3) agent.log"
    echo "4) livekit.log"
    read -rp "Select log [1-4]: " log_choice
    local target=""
    case "${log_choice}" in
        1) target="${LOG_DIR}/gateway.log" ;;
        2) target="${LOG_DIR}/web.log" ;;
        3) target="${LOG_DIR}/agent.log" ;;
        4) target="${LOG_DIR}/livekit.log" ;;
        *) echo "Invalid option."; return ;;
    esac
    if [ -f "${target}" ]; then
        echo -e "${DIM}Displaying last 20 lines of ${target}:${NC}"
        tail -n 20 "${target}"
    else
        echo -e "${YELLOW}Log file ${target} does not exist yet.${NC}"
    fi
}

main() {
    while true; do
        print_menu
        if ! read -rp "Enter option: " choice; then
            echo ""
            break
        fi
        echo ""
        case "${choice}" in
            1)
                start_background_service "gateway" "Go Edge Gateway" "run-gateway.sh"
                ;;
            2)
                start_background_service "web" "WebRTC Token Server & UI" "run-web.sh"
                ;;
            3)
                start_background_service "agent" "LiveKit Voice Agent Worker" "run-agent.sh"
                ;;
            4)
                start_infra
                ;;
            5)
                start_livekit
                ;;
            [sS])
                show_status
                ;;
            [lL])
                tail_logs
                ;;
            [tT])
                run_tests
                ;;
            [xX])
                stop_all
                ;;
            [qQ])
                echo -e "${GREEN}Exiting Prism Service Controller. Active background services continue running.${NC}"
                exit 0
                ;;
            *)
                echo -e "${RED}[!] Invalid option: ${choice}${NC}"
                ;;
        esac
        echo ""
        read -rp "Press Enter to return to menu..." _ || true
    done
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
    main "$@"
fi
