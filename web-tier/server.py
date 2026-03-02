import os
import time
import asyncio
import aioboto3
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.responses import PlainTextResponse
import uvicorn


app = FastAPI()

ASU_ID = "1233365993"
IN_BUCKET = f"{ASU_ID}-in-bucket"
REQ_QUEUE = f"{ASU_ID}-req-queue"
RESP_QUEUE = f"{ASU_ID}-resp-queue"

aws_limit = asyncio.Semaphore(500)

pending_responses = {}

@app.on_event("startup")
async def start_client():
    session = aioboto3.Session()
    app.state.s3_client = await session.client("s3", region_name="us-east-1").__aenter__()
    app.state.sqs_client = await session.client("sqs", region_name="us-east-1").__aenter__()

    req_response = await app.state.sqs_client.get_queue_url(QueueName=REQ_QUEUE)
    app.state.req_queue_url = req_response["QueueUrl"]

    resp_response = await app.state.sqs_client.get_queue_url(QueueName=RESP_QUEUE)
    app.state.resp_queue_url = resp_response["QueueUrl"]

    asyncio.create_task(poll_responses())

@app.on_event("shutdown")
async def shutdown_client():
    await app.state.s3_client.__aexit__(None, None, None)
    await app.state.sqs_client.__aexit__(None, None, None)

# Async upload to S3
async def upload_file_to_s3(file: UploadFile):
    content = await file.read()
    async with aws_limit:
        await app.state.s3_client.put_object(
            Bucket=IN_BUCKET,
            Key=file.filename,
            Body=content
        )
    
# Async to send a message to the SQS request Queue
async def send_sqs_request(filename: str):
    async with aws_limit:
        await app.state.sqs_client.send_message(
            QueueUrl=app.state.req_queue_url,
            MessageBody=filename
        )
    print(f"Sent request to SQS: {filename}")

# Async to get values from the SQS response Queue
async def poll_responses():
    while True:
        try:
            async with aws_limit:
                resp = await app.state.sqs_client.receive_message(
                    QueueUrl=app.state.resp_queue_url,
                    MaxNumberOfMessages=10,
                    WaitTimeSeconds=1
                )
            messages = resp.get("Messages", [])
            for msg in messages:
                body = msg.get("Body", "")
                prefix, _ = body.split(":", 1)
                future = pending_responses.pop(prefix, None)
                # print(f"Current futures: {list(response_futures.keys())} at {time.time()}")
                if future and not future.done():
                    future.set_result(body)
                    async with aws_limit:
                        await app.state.sqs_client.delete_message(
                            QueueUrl=app.state.resp_queue_url,
                            ReceiptHandle=msg["ReceiptHandle"]
                        )
                    print(f"Delivered response for {prefix} -> {body} at {time.time()}")
                else:
                    async with aws_limit:
                        await app.state.sqs_client.delete_message(
                            QueueUrl=app.state.resp_queue_url,
                            ReceiptHandle=msg["ReceiptHandle"]
                        )
                    print(f"No pending request for {prefix}, message deleted.")
        except Exception as e:
            print(f"[ERROR] Poller error: {e}")
        await asyncio.sleep(0.1)

@app.post("/", response_class=PlainTextResponse)
async def main_handler(inputFile: UploadFile = File(...)):
    try:
        prefix = f"{os.path.splitext(inputFile.filename)[0]}"

        loop = asyncio.get_running_loop()
        future = loop.create_future()
        pending_responses[prefix] = future
        # print(f"Registered future for key: {prefix}. Current futures: {list(response_futures.keys())} at {time.time()}")

        upload_task = asyncio.create_task(upload_file_to_s3(inputFile))
        await send_sqs_request(inputFile.filename)
        await upload_task
        result = await asyncio.wait_for(future, timeout=150)

        return result
    except Exception as e:
        pending_responses.pop(prefix, None)
        raise HTTPException(status_code=500, detail=str(e))

if __name__ == "__main__":
    uvicorn.run("server:app", host="0.0.0.0", port=8000)
