FROM python:3.13-slim
WORKDIR /app
COPY src/ src/
COPY policies/ policies/
COPY experiments/data/bot_replies.json experiments/data/
USER 65532:65532
ENTRYPOINT ["python", "-B", "-m", "src"]
CMD ["demo"]
