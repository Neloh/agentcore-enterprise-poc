# 0012. Mocked suppliers and failure injection

Status: accepted

## Decision
- Flights and resorts come from a mock supplier service (an MCP tool server) with fixture data.
- The mock supports failure injection through a header or config: latency, 5xx, timeouts, duplicate responses. This lets us test idempotency, retries and degradation on purpose.
- No real booking, no real charge, no real PII in any fixture or test.

## Consequences
- The article can show fault behaviour reproducibly.
- It does not demonstrate integration with a real supplier. It must say so.
