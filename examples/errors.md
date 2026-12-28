# Common errors
## PaymentTimeoutException
The payment provider did not reply within 30 seconds. Check the provider status page before retrying, because a retry can charge the customer twice.
## Login loop
Users return to the login page when the server clock is wrong. Synchronise the clock and restart the auth service.
