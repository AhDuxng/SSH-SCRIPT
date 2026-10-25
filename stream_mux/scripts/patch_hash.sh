#!/usr/bin/env bash
# Công thức băm dùng chung cho bước build và bước chạy SSH3.

stream_mux_ssh3_cc() {
    local value="${SSH3_CC:-reno}"
    value="$(printf '%s' "$value" | tr '[:upper:]' '[:lower:]')"
    case "$value" in
        reno|cubic) printf '%s\n' "$value" ;;
        *) echo "SSH3_CC phải là reno hoặc cubic, nhận được: $value" >&2; return 2 ;;
    esac
}

stream_mux_patch_hash() {
    local shared_dir="$1" cc
    cc="$(stream_mux_ssh3_cc)" || return 2
    {
        shasum -a 256 \
            "$shared_dir/patches/ssh3_mux_stdio.patch" \
            "$shared_dir/patches/ssh3_jwt_clock_skew.patch" \
            "$shared_dir/patches/ssh3_qlog.patch" \
            "$shared_dir/patches/quic_go_cubic.patch" \
            "$shared_dir/scripts/prepare_quic_cc.sh"
        printf 'cc_algorithm=%s\n' "$cc"
    } | shasum -a 256 | awk '{print $1}'
}
