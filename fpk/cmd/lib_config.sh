#!/bin/bash
# LibreTV 配置读写公共库

export LANG="${LANG:-C.UTF-8}"
export LC_ALL="${LC_ALL:-C.UTF-8}"

META_ENV="${TRIM_PKGVAR}/meta.env"

sh_quote() {
    local s="$1"
    printf "'%s'" "$(printf '%s' "$s" | sed "s/'/'\\\\''/g")"
}

trim_str() {
    printf '%s' "$1" | tr -d '\r\n' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//'
}

is_valid_port() {
    case "$1" in
        ''|*[!0-9]*) return 1 ;;
    esac
    [ "$1" -ge 1000 ] && [ "$1" -le 65535 ]
}

gen_hex_secret() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex 32 2>/dev/null && return 0
    fi
    od -An -tx1 -N32 /dev/urandom 2>/dev/null | tr -d ' \n'
}

normalize_subscriptions() {
    local raw
    raw="$(trim_str "$1")"
    [ -z "$raw" ] && { printf ''; return 0; }
    case "$raw" in
        \[*\]) printf '%s' "$raw" ;;
        *)
            # 单个 URL 或逗号分隔 URL 自动封装为 JSON 数组
            local out="["
            local first=1
            local IFS=','
            for item in $raw; do
                item="$(trim_str "$item")"
                [ -z "$item" ] && continue
                item="${item//\\/\\\\}"
                item="${item//\"/\\\"}"
                if [ $first -eq 1 ]; then
                    out="${out}\"${item}\""
                    first=0
                else
                    out="${out},\"${item}\""
                fi
            done
            out="${out}]"
            if [ "$out" = "[]" ]; then
                printf ''
            else
                printf '%s' "$out"
            fi
            ;;
    esac
}

libretv_load_config() {
    DATA_DIR="${TRIM_PKGVAR}/data"
    PORT="${TRIM_SERVICE_PORT:-8080}"
    PASSWORD=""
    PROXY_SECRET=""
    DEFAULT_RECOMMEND_SOURCE="douban"
    LIVE_ALLOW_PRIVATE="0"
    DEFAULT_SUBSCRIPTIONS=""

    if [ -f "${META_ENV}" ]; then
        # shellcheck disable=SC1090
        . "${META_ENV}" 2>/dev/null || true
    fi

    [ -n "${DATA_DIR:-}" ] || DATA_DIR="${TRIM_PKGVAR}/data"

    if [ -f "${DATA_DIR}/config.env" ]; then
        # shellcheck disable=SC1090
        . "${DATA_DIR}/config.env" 2>/dev/null || true
    fi
}

libretv_write_config_from_wizard() {
    local mode="${1:-install}"
    mkdir -p "${TRIM_PKGVAR}" 2>/dev/null || true

    libretv_load_config

    local old_data_dir="${DATA_DIR}"
    local old_port="${PORT}"
    local old_password="${PASSWORD}"
    local old_secret="${PROXY_SECRET}"
    local old_rec="${DEFAULT_RECOMMEND_SOURCE}"
    local old_priv="${LIVE_ALLOW_PRIVATE}"
    local old_subs="${DEFAULT_SUBSCRIPTIONS}"

    # 1. 数据与缓存目录
    local new_data_dir="${old_data_dir}"
    if [ "${mode}" = "install" ] || [ "${mode}" = "config" ]; then
        local w_dir
        w_dir="$(trim_str "${data_dir:-}")"
        if [ -n "${w_dir}" ] && [ "${w_dir#/}" != "${w_dir}" ]; then
            new_data_dir="${w_dir}"
        else
            new_data_dir="${TRIM_PKGVAR}/data"
        fi
    elif [ "${mode}" = "upgrade" ]; then
        local w_dir
        w_dir="$(trim_str "${data_dir:-}")"
        if [ -n "${w_dir}" ] && [ "${w_dir#/}" != "${w_dir}" ]; then
            new_data_dir="${w_dir}"
        fi
    fi

    if ! mkdir -p "${new_data_dir}/cache" "${new_data_dir}/logs" 2>/dev/null; then
        echo "错误：无法创建数据目录 ${new_data_dir}" > "${TRIM_TEMP_LOGFILE:-/dev/stderr}"
        return 1
    fi

    # 若外部目录原本已有 config.env，先合并其中的密钥与密码作为兜底
    if [ "${new_data_dir}" != "${old_data_dir}" ] && [ -f "${new_data_dir}/config.env" ]; then
        local saved_pw="${old_password}"
        local saved_sec="${old_secret}"
        # shellcheck disable=SC1090
        . "${new_data_dir}/config.env" 2>/dev/null || true
        [ -n "${old_password}" ] || old_password="${PASSWORD:-$saved_pw}"
        [ -n "${old_secret}" ] || old_secret="${PROXY_SECRET:-$saved_sec}"
    fi

    # 2. 端口
    local new_port="${old_port:-8080}"
    local w_port
    w_port="$(trim_str "${port:-}")"
    if is_valid_port "${w_port}"; then
        new_port="${w_port}"
    fi

    # 3. 密码（升级/配置留空则保留原密码）
    local new_password="${old_password}"
    if [ -n "${password:-}" ]; then
        new_password="${password}"
    fi

    # 4. 签名密钥（仅首次生成并持久化）
    local new_secret="${old_secret}"
    if [ -z "${new_secret}" ]; then
        new_secret="$(gen_hex_secret)"
    fi

    # 5. 推荐源
    local new_rec="${old_rec:-douban}"
    case "${recommend_source:-}" in
        douban|bangumi|hot-list) new_rec="${recommend_source}" ;;
    esac

    # 6. 内网 IPTV 放行
    local new_priv="${old_priv:-0}"
    case "${live_allow_private:-}" in
        0|1) new_priv="${live_allow_private}" ;;
    esac

    # 7. 预置订阅
    local new_subs="${old_subs}"
    if [ "${mode}" = "install" ] || [ "${mode}" = "config" ]; then
        new_subs="$(normalize_subscriptions "${default_subscriptions:-}")"
    fi

    # 写入 meta.env
    {
        printf 'DATA_DIR=%s\n' "$(sh_quote "${new_data_dir}")"
    } > "${META_ENV}"

    # 写入持久化 config.env
    {
        printf '# LibreTV 飞牛应用配置（可按需追加自定义环境变量）\n'
        printf 'PORT=%s\n' "$(sh_quote "${new_port}")"
        printf 'PASSWORD=%s\n' "$(sh_quote "${new_password}")"
        printf 'PROXY_SECRET=%s\n' "$(sh_quote "${new_secret}")"
        printf 'DEFAULT_RECOMMEND_SOURCE=%s\n' "$(sh_quote "${new_rec}")"
        printf 'LIVE_ALLOW_PRIVATE=%s\n' "$(sh_quote "${new_priv}")"
        printf 'DEFAULT_SUBSCRIPTIONS=%s\n' "$(sh_quote "${new_subs}")"
    } > "${new_data_dir}/config.env"
    chmod 600 "${new_data_dir}/config.env" 2>/dev/null || true

    DATA_DIR="${new_data_dir}"
    PORT="${new_port}"
    PASSWORD="${new_password}"
    PROXY_SECRET="${new_secret}"
    DEFAULT_RECOMMEND_SOURCE="${new_rec}"
    LIVE_ALLOW_PRIVATE="${new_priv}"
    DEFAULT_SUBSCRIPTIONS="${new_subs}"
    return 0
}
