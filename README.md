# KENZUP_PAYMENT_PLATFROM

## tests 

curl -X POST http://localhost:8000/v1/payments \   
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: order-casa-1002" \
  -d '{"merchant_id": "marjane-casa-01", "amount": 250.00, "currency": "MAD"}'
