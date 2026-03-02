# ElasticFace: High-Throughput Cloud Face Recognition

ElasticFace is a custom-built, auto-scaling face recognition system deployed on AWS IaaS. It leverages a multi-tier architecture to handle fluctuating workloads, scaling from 0 to 15 EC2 instances dynamically based on SQS queue depth.

## 🚀 Key Highlights

* **Custom Autoscaler**: A bespoke controller that manages EC2 lifecycles without using AWS Auto Scaling Groups, optimizing for cost and cold-start latency.
* **Asynchronous Processing**: Decouples the Web Tier from the App Tier using Amazon SQS, ensuring the system remains responsive under heavy load.
* **High Performance**: Successfully processes 100 concurrent requests in under 97 seconds with an average latency of < 1.2s.

## 🏗️ Architecture

The system follows a strict decoupling pattern to ensure fault tolerance and scalability, matching the architectural diagram:

```mermaid
graph LR
    User(((Users)))
    
    subgraph AWS [AWS]
        WT[Web Tier<br>Controller]
        
        RQ[[Request Queue]]
        ResQ[[Response Queue]]
        
        AT[App Tier]
        
        IB[(Input Bucket)]
        OB[(Output Bucket)]
        
        WT -- Requests ---> RQ
        RQ -- Requests ---> AT
        AT -- Results ---> ResQ
        ResQ -- Results ---> WT
        
        WT -- Images --------> IB
        IB -- Images ---> AT
        AT -- Results ---> OB
        
        WT -. Autoscaling .-> AT
    end
    
    User -- Images ---> WT
    WT -- Results ---> User
```

* **Web Tier & Controller**: The main entry point. It receives images from users via HTTP POST. It uploads the images to the **Input Bucket** (S3) and sends processing requests (pointers) to the **Request Queue** (SQS). It also contains a "Controller" that monitors the Request Queue depth and manages the autoscaling of the App Tier fleet. Once processing is done, the Web Tier reads the results from the **Response Queue** and returns them to the user.
* **App Tier**: A distributed fleet of EC2 worker instances running PyTorch-based face recognition. They consume messages from the **Request Queue**, fetch the corresponding high-resolution image from the **Input Bucket**, perform the face recognition inference, write the result to the **Output Bucket** (S3), and push a completion message to the **Response Queue**.
* **Storage & Messaging**:
  * **Input Bucket (S3)**: Stores raw images uploaded by users.
  * **Output Bucket (S3)**: Stores result data.
  * **Request Queue (SQS)**: Stores messages indicating which images need processing.
  * **Response Queue (SQS)**: Stores completion messages with the inference results.

## 🧠 Engineering Challenges & Solutions

### 1. Optimizing Latency with Asynchronous Decoupling
The project required the Web Tier to handle image uploads and return results within the same HTTP request.
* **The Challenge**: Standard synchronous processing would cause the Web Tier to time out while waiting for the App Tier to scale up and process the image.
* **The Solution**: I implemented a high-performance polling mechanism in the Web Tier using Python’s `asyncio`. While the image is processed by the App Tier, the Web Tier asynchronously monitors the response queue for the specific filename's result. This allows the system to achieve an average latency of < 1.2 seconds for 100 concurrent requests.

### 2. Bespoke Autoscaling vs. AWS Managed Services
AWS Auto Scaling groups were strictly prohibited.
* **The Challenge**: Creating a responsive controller that could scale from 0 to 15 instances without over-provisioning or incurring unnecessary costs.
* **The Solution**: I developed a custom controller acting as a "Look-Ahead" monitor. It tracks the number of messages in the request queue and the current number of running App Tier instances. By adjusting the fleet size dynamically, the system correctly scales out under load and scales down to 0 when the workload is complete.

### 3. Zero-Payload Queueing
To ensure the system followed true IaaS patterns, the SQS request queue had a strict maximum message size.
* **The Challenge**: Forbidding the transfer of image data directly through the queue.
* **The Solution**: I implemented a Pointer-Based Messaging pattern. The Web Tier uploads the raw image to the Input Bucket and sends only the filename as a "pointer" in the SQS message. The App Tier then uses this pointer to fetch the high-resolution image from S3 for inference.

### 4. Resource Lifecycle Management
To reduce startup overhead, all 15 application tier instances were pre-initialized to a stopped state.
* **The Challenge**: Minimizing the "Cold Start" time when a sudden burst of 100 requests arrives.
* **The Solution**: The controller uses the `boto3` bulk start command to transition instances from stopped to running simultaneously, ensuring that the processing fleet reaches full capacity rapidly.

## 🛠️ Tech Stack

* **Language**: Python
* **Cloud**: AWS (EC2, S3, SQS, IAM)
* **ML Framework**: PyTorch (Torchvision)
* **Infrastructure**: Linux/Ubuntu AMI

## ⚙️ Custom Autoscaling Policy

To maintain Free Tier eligibility while maximizing throughput, the controller implements the following logic:
* **Scale to Zero**: When no requests are pending, all App Tier instances are stopped to eliminate compute costs.
* **Upper Bound**: Capped at 15 concurrent EC2 instances.
* **1:1 Mapping**: Each instance fetches and processes exactly one request at a time to maintain predictable scaling.
* **Immediate Scale-In**: Instances stop immediately after their last task if the queue is empty.

## 📂 Project Structure

```plaintext
├── app-tier/
│   └── backend.py       # ML Inference & S3/SQS worker logic
├── web-tier/
│   ├── server.py        # Web server for HTTP request handling
│   └── controller.py    # Custom EC2 Autoscaling logic embedded in Web Tier
├── credentials/
│   └── credentials.txt  # AWS IAM Access Keys (Git-ignored)
└── README.md
```

## 🚦 Usage & Testing

### API Endpoint
The Web Tier listens on port 8000 and accepts `multipart/form-data`.

**Request:**
```bash
curl -X POST "http://<Web-Tier-IP>:8000/" \
     -F "inputFile=@test_000.jpg"
```

**Response:**
```plaintext
test_000:Paul
```