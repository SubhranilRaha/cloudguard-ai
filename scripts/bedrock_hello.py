"""Bedrock basics: one Converse API call, showing each setting.

Cost: a few hundred tokens with Nova Lite, a tiny fraction of a cent.
"""

import boto3

REGION = "ap-south-1"
MODEL_ID = "apac.amazon.nova-lite-v1:0"   # cross-region inference profile (APAC)

# bedrock-runtime = the API that RUNS models (bedrock = the one that MANAGES them)
client = boto3.client("bedrock-runtime", region_name=REGION)

response = client.converse(
    modelId=MODEL_ID,
    # System prompt: the model's standing instructions (role, rules, output format)
    system=[{"text": "You are a concise AWS cost analyst. Answer in one sentence."}],
    # Messages: the conversation so far; here a single user turn
    messages=[
        {
            "role": "user",
            "content": [{"text": "Why might an AWS bill jump overnight?"}],
        }
    ],
    inferenceConfig={
        "maxTokens": 100,     # hard cap on the reply length (and its cost)
        "temperature": 0.2,   # low = focused and repeatable; high = more varied
        "topP": 0.9,          # sample only from the most likely 90% of words
    },
)

reply = response["output"]["message"]["content"][0]["text"]
usage = response["usage"]            # tokens are what you pay for

print("Reply:      ", reply)
print("Stop reason:", response["stopReason"])        # end_turn = finished; max_tokens = cut off
print(f"Tokens:      {usage['inputTokens']} in, {usage['outputTokens']} out")
print(f"Latency:     {response['metrics']['latencyMs']} ms")
