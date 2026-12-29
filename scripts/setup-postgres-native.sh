#!/usr/bin/env bash
# 为 PostgreSQL 原生检查准备 initdb、psql 和 pg_ctl。作者：张彦龙
# 本脚本只准备本机工具链，不连接已有业务库，也不改写现有 PG 连接环境。
set -euo pipefail

find_bindir() {
  local dir version
  if command -v initdb >/dev/null 2>&1 && command -v psql >/dev/null 2>&1 && command -v pg_ctl >/dev/null 2>&1; then
    dirname "$(command -v initdb)"
    return 0
  fi
  if [[ -d /usr/lib/postgresql ]]; then
    for version in 18 17 16; do
      dir="/usr/lib/postgresql/${version}/bin"
      if [[ -x "${dir}/initdb" && -x "${dir}/psql" && -x "${dir}/pg_ctl" ]]; then
        printf '%s\n' "${dir}"
        return 0
      fi
    done
  fi
  for dir in \
    /usr/local/pgsql/bin \
    /opt/homebrew/opt/postgresql@16/bin \
    /usr/local/opt/postgresql@16/bin \
    /opt/homebrew/opt/postgresql@17/bin \
    /usr/local/opt/postgresql@17/bin
  do
    if [[ -x "${dir}/initdb" && -x "${dir}/psql" && -x "${dir}/pg_ctl" ]]; then
      printf '%s\n' "${dir}"
      return 0
    fi
  done
  return 1
}

append_github_path() {
  local dir="$1"
  if [[ -n "${GITHUB_PATH:-}" ]]; then
    printf '%s\n' "${dir}" >> "${GITHUB_PATH}"
  fi
}

print_versions() {
  local dir="$1"
  echo "PostgreSQL 工具目录：${dir}"
  "${dir}/initdb" --version
  "${dir}/psql" --version
  "${dir}/pg_ctl" --version
}

if bindir="$(find_bindir)"; then
  append_github_path "${bindir}"
  print_versions "${bindir}"
  exit 0
fi

if [[ "$(id -u)" -eq 0 ]]; then
  echo "请使用非 root 账号安装并运行 PostgreSQL 原生检查。" >&2
  exit 1
fi

if command -v apt-get >/dev/null 2>&1; then
  echo "未在 PATH 中找到 PostgreSQL 16+ 工具，开始安装 postgresql-16。"
  if command -v sudo >/dev/null 2>&1; then
    sudo apt-get update
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y postgresql-16 postgresql-client-16
  else
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y postgresql-16 postgresql-client-16
  fi
  if bindir="$(find_bindir)"; then
    append_github_path "${bindir}"
    print_versions "${bindir}"
    exit 0
  fi
fi

cat >&2 <<'EOF'
请安装 PostgreSQL 16+，并把 initdb、psql 和 pg_ctl 放在 PATH 中。
Debian / Ubuntu 可执行：
  sudo apt-get update
  sudo apt-get install -y postgresql-16 postgresql-client-16
  export PATH="/usr/lib/postgresql/16/bin:${PATH}"
macOS Homebrew 可执行：
  brew install postgresql@16
  export PATH="$(brew --prefix postgresql@16)/bin:${PATH}"
安装完成后重新运行：
  bash scripts/setup-postgres-native.sh
  npm run test:postgres-native
EOF
exit 1
