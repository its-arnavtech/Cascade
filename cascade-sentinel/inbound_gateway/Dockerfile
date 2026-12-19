# Self-contained (own go.mod, no shared requirements.txt) -- build with
# THIS directory as context, not the project root:
#   docker build -t cascade-sentinel-inbound-gateway:phase2-slice2 inbound_gateway/
#
# Multi-stage build compiles the Go binary INSIDE the container -- no Go
# toolchain needed on the host. `go mod tidy` resolves and pins
# dependencies (kafka-go) and generates go.sum during the build itself.
FROM golang:1.23-alpine AS builder
WORKDIR /src
COPY go.mod ./
COPY main.go ./
RUN go mod tidy && CGO_ENABLED=0 go build -o /inbound-gateway .

FROM alpine:3.20
COPY --from=builder /inbound-gateway /inbound-gateway
EXPOSE 8080
ENTRYPOINT ["/inbound-gateway"]
