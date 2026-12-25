# API examples

Start the server with `python -m app`. These use bash; in PowerShell write `curl.exe`, and see `/docs`
for a form-based alternative. The examples assume the sample data that loads on first start.

```bash
BANK=http://127.0.0.1:8000/api/bank
HOSPITAL=http://127.0.0.1:8000/api/hospital      # the university is /api/campus
JSON='Content-Type: application/json'
```

## Visitors (no sign-in)

```bash
curl $BANK/config                      # wording and priority classes
curl $BANK/queues                      # services, people waiting, current wait
curl $BANK/queues/1/status             # tokens in line, with positions and estimates
curl $BANK/board                       # the waiting-room screen

# Take a ticket. Sending the same Idempotency-Key again returns the same ticket.
curl -X POST $BANK/queues/1/tickets -H "$JSON" -H 'Idempotency-Key: my-first-ticket'

# Use the "key" from that answer
KEY=paste-key-here
curl $BANK/track/$KEY
curl -X POST $BANK/track/$KEY/sooner -H "$JSON" -d '{"priority": "assisted"}'
curl -X POST $BANK/track/$KEY/delay    # 10 more minutes, twice at most
curl -X POST $BANK/track/$KEY/cancel

# Hospital: join and report a danger sign in one request
curl -X POST $HOSPITAL/queues/2/tickets -H "$JSON" -d '{"red_flag": true, "note": "Chest pain"}'

curl -N $BANK/stream                   # a message whenever something changes
```

## Staff

```bash
curl -c bank.txt -X POST $BANK/login -H "$JSON" -d '{"username": "agent", "passcode": "demo-1234"}'

curl -b bank.txt $BANK/counters
curl -b bank.txt -X POST $BANK/counters/2/next        # note the token it returns
curl -b bank.txt $BANK/counters/2/desk

TOKEN=C-116
curl -b bank.txt $BANK/tickets/$TOKEN
curl -b bank.txt -X POST $BANK/tickets/$TOKEN/recall -H "$JSON" -d '{"counter_id": 2}'
curl -b bank.txt -X POST $BANK/tickets/$TOKEN/skip -H "$JSON" -d '{"counter_id": 2}'
curl -b bank.txt -X POST $BANK/tickets/$TOKEN/restore                                  # they came back
curl -b bank.txt -X POST $BANK/tickets/$TOKEN/priority -H "$JSON" -d '{"priority": "premier"}'
curl -b bank.txt -X POST $BANK/counters/2/next
curl -b bank.txt -X POST $BANK/tickets/$TOKEN/serve -H "$JSON" -d '{"counter_id": 2}'

# Send someone on to another service (leave counter_id out for a waiting ticket)
curl -b bank.txt -X POST $BANK/tickets/K-053/transfer -H "$JSON" -d '{"queue_id": 2}'
curl -b bank.txt -X PATCH $BANK/counters/2 -H "$JSON" -d '{"status": "closed"}'
```

## Managers

```bash
curl -c boss.txt -X POST $BANK/login -H "$JSON" -d '{"username": "manager", "passcode": "demo-1234"}'

curl -b boss.txt "$BANK/insights?hours=8"
curl -b boss.txt "$BANK/insights/export.csv?hours=24"
curl -b boss.txt "$BANK/events?limit=20"
curl -b boss.txt -X POST $BANK/queues -H "$JSON" -d '{"name": "Safe deposit", "prefix": "S", "default_service_seconds": 420}'
curl -b boss.txt -X PATCH $BANK/queues/7 -H "$JSON" -d '{"accepting": false}'
curl -b boss.txt -X POST $BANK/counters -H "$JSON" -d '{"name": "Counter 8", "queue_ids": [1, 7]}'
curl -b boss.txt -X DELETE $BANK/counters/8
curl -b boss.txt -X DELETE $BANK/queues/7
curl -b boss.txt -X POST $BANK/staff -H "$JSON" -d '{"username": "sam", "display_name": "Sam", "passcode": "a-long-passcode"}'
```
