FROM node:22-bookworm-slim AS cli
RUN npm install --global @openai/codex @anthropic-ai/claude-code

FROM python:3.12-slim
RUN apt-get update \
 && apt-get install --yes --no-install-recommends git \
 && rm -rf /var/lib/apt/lists/*
COPY --from=cli /usr/local/bin/node /usr/local/bin/node
COPY --from=cli /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/@openai/codex/bin/codex.js /usr/local/bin/codex \
 && chmod +x /usr/local/lib/node_modules/@anthropic-ai/claude-code/cli-wrapper.cjs \
 && ln -s /usr/local/lib/node_modules/@anthropic-ai/claude-code/cli-wrapper.cjs /usr/local/bin/claude
WORKDIR /service
COPY pyproject.toml README.md ./
COPY app ./app
COPY config ./config
RUN pip install --no-cache-dir .
RUN useradd --create-home --uid 10001 reviewer \
 && mkdir -p /service/data /service/workspaces \
 && chown -R reviewer:reviewer /service \
 && chmod -R a+rX /service \
 && chmod 755 /home/reviewer
USER reviewer
EXPOSE 8000
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
