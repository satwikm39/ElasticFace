import time
import boto3
import subprocess
import os

ASU_ID = "1233365993"
REGION = "us-east-1"

IN_BUCKET = f"{ASU_ID}-in-bucket"
OUT_BUCKET = f"{ASU_ID}-out-bucket"
REQ_QUEUE = f"{ASU_ID}-req-queue"
RESP_QUEUE = f"{ASU_ID}-resp-queue"

s3 = boto3.client('s3', region_name=REGION)
sqs = boto3.resource('sqs', region_name=REGION)

req_queue = sqs.get_queue_by_name(QueueName=REQ_QUEUE)
resp_queue = sqs.get_queue_by_name(QueueName=RESP_QUEUE)

# Use the deep learning model provided.
def perform_face_recognition(image_path):
    try:
        result = subprocess.run(
            ["python3", "face_recognition.py", image_path],
            capture_output=True,
            text=True
        )
        output = result.stdout.strip()
        if result.returncode != 0:
            raise Exception(f"Error in face recognition script: {result.stderr}")
        return output
    except Exception as e:
        print(f"Face recognition failed: {e}")
        return "Unknown"

# Download the file from S3, upload to output bucket and send message in response queue. 
def process_request(message):
    filename = message.body
    local_filepath = f"/tmp/{filename}"
    
    try:
        s3.download_file(IN_BUCKET, filename, local_filepath)
        print(f"")
    except Exception as e:
        print(f"Error downloading {filename} from S3: {e}")
        return

    prediction = perform_face_recognition(local_filepath)
    
    output_key = os.path.splitext(filename)[0]

    try:
        s3.put_object(Bucket=OUT_BUCKET, Key=output_key, Body=prediction)
    except Exception as e:
        print(f"Error uploading result to S3: {e}")
        return

    result_message = f"{output_key}:{prediction}"
    try:
        resp_queue.send_message(MessageBody=result_message)
    except Exception as e:
        print(f"Error sending result to SQS: {e}")

    message.delete()
    print(f"Processed {filename} with prediction: {prediction}")

# Continuous polling for requests
def poll_requests():
    while True:
        messages = req_queue.receive_messages(MaxNumberOfMessages=1, WaitTimeSeconds=10, VisibilityTimeout=60)
        if not messages:
            continue
        for message in messages:
            process_request(message)

if __name__ == "__main__":
    poll_requests()