def handle(payload, ctx):
    return round(payload['budget'] - payload['actual'], 2)
