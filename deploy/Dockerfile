FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir cryptography==50.0.0
COPY sokurank /app/sokurank
ENV PYTHONDONTWRITEBYTECODE=1
RUN useradd --system --uid 10001 --create-home soku
USER 10001
EXPOSE 8443/tcp 8444/udp
ENTRYPOINT ["python","-m","sokurank.internet_room"]
