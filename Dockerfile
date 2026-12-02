FROM python:3.13-slim

WORKDIR /app

# Create non-root user (compatible with Hugging Face Spaces UID 1000 & Render)
RUN useradd -m -u 1000 appuser

COPY --chown=appuser:appuser backend ./backend
COPY --chown=appuser:appuser static ./static
COPY --chown=appuser:appuser server.py ./server.py
RUN mkdir -p /app/storage && chown -R appuser:appuser /app/storage

USER appuser

ENV HOST=0.0.0.0
ENV PORT=7860
ENV PUBLIC_MODE=1

EXPOSE 7860

CMD ["python3", "server.py"]
