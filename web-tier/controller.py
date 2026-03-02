import asyncio
import aioboto3

ASU_ID = "1233365993"
MAX_APP_TIER_INSTANCES = 15
REGION = "us-east-1"
APP_TIER_INSTANCE_BASE_NAME = "app-tier-instance"
REQ_QUEUE_NAME = f"{ASU_ID}-req-queue"

async def get_request_queue_counts(sqs_client, queue_url):
    resp = await sqs_client.get_queue_attributes(
        QueueUrl=queue_url,
        AttributeNames=['ApproximateNumberOfMessages']
    )
    attributes = resp['Attributes']
    visible = int(attributes.get('ApproximateNumberOfMessages', 0))
    in_flight = 0
    if visible == 0:
        # await asyncio.sleep(0.1)
        resp = await sqs_client.get_queue_attributes(
            QueueUrl=queue_url,
            AttributeNames=['ApproximateNumberOfMessages', 'ApproximateNumberOfMessagesNotVisible']
        )
        attributes = resp['Attributes']
        visible = int(attributes.get('ApproximateNumberOfMessages', 0))
        in_flight = int(attributes.get('ApproximateNumberOfMessagesNotVisible', 0))
    total = visible + in_flight
    return visible, in_flight, total

async def get_running_app_tier_instances(ec2):
    filters = [
        {'Name': 'tag:Type', 'Values': ['app-tier']},
        {'Name': 'instance-state-name', 'Values': ['running']}
    ]
    running_instances = []
    async for instance in ec2.instances.filter(Filters=filters):
        running_instances.append(instance)
    return running_instances

async def get_stopped_app_instances(ec2):
    filters = [
        {'Name': 'tag:Name', 'Values': [f"{APP_TIER_INSTANCE_BASE_NAME}-{i}" for i in range(1, MAX_APP_TIER_INSTANCES + 1)]},
        {'Name': 'instance-state-name', 'Values': ['stopped']}
    ]
    stopped_instances = []
    async for instance in ec2.instances.filter(Filters=filters):
        stopped_instances.append(instance)
    return stopped_instances

async def start_instances(ec2, num_to_start):
    stopped_instances = await get_stopped_app_instances(ec2)
    if not stopped_instances:
        print("No stopped instances available to start.")
        return
    instances_to_start = stopped_instances[:num_to_start]
    instance_ids = [instance.id for instance in instances_to_start]
    print(f"Starting {len(instance_ids)} instances: {instance_ids}")
    await ec2.instances.filter(InstanceIds=instance_ids).start()

async def stop_app_instance(ec2, instance):
    await instance.stop()
    print(f"Stopped app-tier instance: {instance.id}")

async def autoscaler():
    session = aioboto3.Session()
    # Persistent connections for SQS and EC2
    async with session.client('sqs', region_name=REGION) as sqs_client, \
             session.resource('ec2', region_name=REGION) as ec2:

        req_response = await sqs_client.get_queue_url(QueueName=REQ_QUEUE_NAME)
        req_queue_url = req_response['QueueUrl']
        while True:
            visible, in_flight, total = await get_request_queue_counts(sqs_client, req_queue_url)
            running_instances = await get_running_app_tier_instances(ec2)
            num_running_instances = len(running_instances)

            print(f"Visible: {visible}, In-flight: {in_flight}, Total: {total}, Running instances: {num_running_instances}")

            # Scale out
            if visible > num_running_instances and num_running_instances < MAX_APP_TIER_INSTANCES:
                num_to_start = min(visible - num_running_instances, MAX_APP_TIER_INSTANCES - num_running_instances)
                await start_instances(ec2, num_to_start)

            # Scale in
            if total == 0 and num_running_instances > 0:
                print(f"Scaling in: Stopping {num_running_instances} running instance(s)")
                for instance in running_instances:
                    await stop_app_instance(ec2, instance)

            await asyncio.sleep(0.5)

async def main():
    await autoscaler()

if __name__ == "__main__":
    asyncio.run(main())
