import boto3

creds = {}
with open('.env', 'r') as f:
    for line in f:
        line = line.strip()
        if '=' in line and not line.startswith('#'):
            k, v = line.split('=', 1)
            creds[k.strip()] = v.strip()

region = creds.get('AWS_DEFAULT_REGION', 'ap-south-1')
key    = creds.get('AWS_ACCESS_KEY_ID')
secret = creds.get('AWS_SECRET_ACCESS_KEY')

# Models to try in order
candidates = [
    'anthropic.claude-sonnet-4-20250514-v1:0',
    'anthropic.claude-sonnet-4-5-20250929-v1:0',
    'anthropic.claude-3-5-sonnet-20241022-v2:0',
    'anthropic.claude-3-haiku-20240307-v1:0',
]

client = boto3.client(
    'bedrock-runtime',
    region_name=region,
    aws_access_key_id=key,
    aws_secret_access_key=secret,
)

print("Testing models to find which one has access granted...")
print("")

for model_id in candidates:
    print("Trying: " + model_id)
    try:
        response = client.converse(
            modelId=model_id,
            messages=[{'role': 'user', 'content': [{'text': 'Say: OK'}]}],
            inferenceConfig={'maxTokens': 10, 'temperature': 0.0},
        )
        text = response['output']['message']['content'][0]['text']
        usage = response.get('usage', {})
        print("  SUCCESS! Response: " + text)
        print("  Input tokens: " + str(usage.get('inputTokens')))
        print("")
        print("USE THIS MODEL ID: " + model_id)
        break
    except Exception as e:
        print("  FAILED: " + str(e)[:120])
    print("")
