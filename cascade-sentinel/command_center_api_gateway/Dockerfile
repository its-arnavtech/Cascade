# Self-contained (own go.mod, no external deps -- uses ClickHouse's HTTP
# interface directly, no driver library). Build with THIS directory as
# context, not the project root:
#   docker build -t cascade-sentinel-command-center-api-gateway:phase2-slice4 command_center_api_gateway/
FROM golang:1.23-alpine AS builder
WORKDIR /src
COPY go.mod ./
COPY main.go ./
RUN go mod tidy && CGO_ENABLED=0 go build -o /command-center-api-gateway .

FROM alpine:3.20
COPY --from=builder /command-center-api-gateway /command-center-api-gateway
EXPOSE 8090
ENTRYPOINT ["/command-center-api-gateway"]
