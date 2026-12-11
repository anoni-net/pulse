FROM ghcr.io/astral-sh/uv:0.13.14 AS uvbin

FROM python:3.15.0-alpine3.24

WORKDIR /app
ADD pyproject.toml \
    uv.lock \
    structs.py \
    countries.py \
    pgdb.py \
    tor_onionoo.py \
    tor.py \
    ./

# uv 從官方 image 複製進來，build 不再連 astral.sh。
#
# 原本是 curl -LsSf https://astral.sh/uv/install.sh | sh。pipeline 的 exit
# code 取自 sh，curl 解不到主機名時 sh 讀到空輸入照樣回 0，&& 鏈不會斷，
# build 一路走到 uv sync 才以 127 收場，訊息完全看不出真正的原因。
COPY --from=uvbin /uv /uvx /bin/

RUN \
    apk update && apk upgrade && \
    apk add --no-cache ca-certificates && \
    uv sync --locked --no-dev && \
    rm -rf /var/cache/apk/* /var/lib/apk/* /etc/apk/cache/*

# uv run 預設會先同步整個專案，連 dev 相依（ruff、httpx）一起裝，容器每次啟動都要連 PyPI 下載，
# 連不上時 collect 與 API 都起不來。映像建置時已經 uv sync --no-dev，執行時不再同步
ENV UV_NO_SYNC=1

# 國家清單在 countries.py，tor.py collect 一次一個依序收集，新增國家不必改這裡
RUN \
    echo "@reboot cd /app; uv run tor.py collect" >> /etc/crontabs/root && \
    echo "5 * * * * cd /app; uv run tor.py collect" >> /etc/crontabs/root

ENTRYPOINT ["/bin/sh", "-c", "crond -f"]
