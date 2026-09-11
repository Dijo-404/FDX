# FDX Product Workflow and System Architecture

This document is the source of truth for the FDX product workflow. FDX is a multi-tenant event-photo delivery platform in which an organization imports event participants, securely enrolls their faces, processes event photographs, and privately delivers matched photographs.

The Mermaid diagrams below describe one login, role-based access, organization tenancy, asynchronous processing, and private delivery.

## 1. Overall FDX workflow

FDX has one login system. There are not separate Admin Login and College Login systems. Authentication issues a JWT/session, resolves the user's role, and routes the user to the correct role-protected frontend area.

```mermaid
flowchart TD
    FDX[FDX] --> Login[Single Login]
    Login --> Auth[Authentication]
    Auth --> JWT[JWT / Session Issued]
    JWT --> Role{Resolve Role}
    Role -->|super_admin| Admin[FDX Management<br/>/admin]
    Role -->|org_admin| Org[College / Company Management<br/>/organization]
    Role -->|staff| Staff[Restricted Organization Workspace<br/>/organization]
```

The frontend already follows this model through role-protected routes. The canonical routing rule is:

```text
One Login
├── role = super_admin → /admin
├── role = org_admin   → /organization
└── role = staff       → /organization (permission restricted)
```

## 2. Super Admin workflow

The Super Admin manages FDX itself rather than individual events.

```mermaid
flowchart LR
    Login[FDX Login] --> Credentials[Email + Password]
    Credentials --> Backend[Backend Authentication]
    Backend --> JWT[JWT Issued]
    JWT --> Role[role = super_admin]
    Role --> Dashboard[Admin Dashboard]
```

The Admin Dashboard should expose:

- Total organizations
- Total organization users
- Total events
- Total photos
- Total storage used
- Processing jobs
- Emails sent
- Failed jobs
- Expiring data
- System health

## 3. Organization management

The Super Admin creates and manages colleges or companies. Do not maintain separate `College` and `Company` tables. Use a single `Organization` entity with a type discriminator:

```text
Organization
├── type = COLLEGE
└── type = COMPANY
```

The organization record contains at least:

| Field            | Purpose                              |
| ---------------- | ------------------------------------ |
| `id`             | Organization identifier              |
| `name`           | College or company name              |
| `type`           | `COLLEGE` or `COMPANY`               |
| `email`          | Primary contact email                |
| `storage_limit`  | Allocated storage quota              |
| `storage_used`   | Current accounted usage              |
| `retention_days` | Default retention policy             |
| `status`         | Active, suspended, or expired state  |
| `created_at`     | Creation timestamp                   |
| `expires_at`     | Optional account/subscription expiry |

```mermaid
flowchart TD
    Admin[Super Admin] --> Organizations[Organizations]
    Organizations --> Create[Create Organization]
    Create --> Details[Enter name, type, contacts,<br/>storage quota, retention, expiry]
    Details --> Save[Create]
    Save --> Active[Organization Becomes Active]
```

## 4. Organization user creation

After creating an organization, the Super Admin creates its administrator:

```mermaid
flowchart TD
    Admin[Super Admin] --> Org[Organization]
    Org --> Create[Create Organization Admin]
    Create --> Details[Name + Email + Organization + Role]
    Details --> Account[Account Created]
    Account --> Invite[Invite Email Sent]
    Invite --> Password[User Sets Password]
```

Example organization membership:

```text
CIT
├── user1@cit.edu → Org Admin
├── user2@cit.edu → Org Admin
└── user3@cit.edu → Staff
```

The minimum role model is `super_admin` and `org_admin`. Staff can be introduced as a restricted organization role; when enabled, it must be permission-scoped rather than equivalent to an Organization Admin.

## 5. Storage and expiry management

Storage quota, retention, and account expiry are primarily controlled by the FDX Super Admin.

Example organization summary:

| Metric       | Example         |
| ------------ | --------------- |
| Organization | College A       |
| Storage      | 120 GB / 200 GB |
| Retention    | 90 days         |
| Events       | 28              |
| Next expiry  | 24 Aug 2026     |

The Admin can configure:

- Storage limit: 100 GB, 500 GB, 1 TB, or another configured value.
- Retention policy: 30, 60, 90, 180, or custom days.
- Account expiry: optional subscription expiry.

A scheduled backend job enforces event-data expiry:

```mermaid
flowchart TD
    Schedule[Scheduled Retention Job] --> Data[Load Event Data]
    Data --> Expired{expiry_date reached?}
    Expired -->|No| Keep[Keep Data]
    Expired -->|Yes| Mark[Mark Event Expired]
    Mark --> Originals[Remove Event Photos]
    Originals --> Derived[Remove Thumbnails and Derived Face Data]
    Derived --> Usage[Update Storage Usage]
    Usage --> Audit[Write Audit Log]
```

## 6. College / Company workflow and tenant isolation

When an Organization Admin logs in, the JWT determines both the role and the organization tenant:

```text
Login
→ JWT
→ role = org_admin
→ organization_id determined
→ Organization Dashboard
```

Tenant isolation is mandatory. If a logged-in user belongs to `organization_id = CIT`, every organization-scoped backend query must effectively include:

```sql
WHERE organization_id = 'CIT'
```

An organization user must never be able to access another organization's events, users, participants, photographs, matches, deliveries, or logs. Authorization must be enforced by the backend, not only hidden in the frontend.

## 7. Organization dashboard

The Organization Dashboard should be organized around:

- Dashboard
- Events
- Participants
- Uploads
- Processing
- Face Matches
- Deliveries
- Logs
- Settings

The frontend areas previously called College Dashboard, Upload Data, Students, Events, Face Detection Data, and Logs evolve into this organization-neutral structure rather than requiring a complete redesign. Use **Participants**, not **Students**, so FDX works for both colleges and companies.

## 8. Event creation workflow

Event creation begins the main FDX business workflow.

```mermaid
flowchart TD
    Admin[Organization Admin] --> Events[Events]
    Events --> Create[Create Event]
    Create --> Details[Name + Description + Date<br/>Location + Retention Period]
    Details --> Save[Create]
    Save --> ID[Event ID Generated]
    ID --> Preparing[Status = Preparing]
```

Example event:

| Field        | Value                           |
| ------------ | ------------------------------- |
| Event        | GDG DevFest 2026                |
| Organization | Chennai Institute of Technology |
| Date         | 12 August 2026                  |
| Status       | Preparing                       |

## 9. Participant upload

The organization imports the people who attended the event from CSV or Excel. An example `participants.csv` is:

```csv
Name,Email
Dijo,dijo@example.com
John,john@example.com
Alex,alex@example.com
```

```mermaid
flowchart LR
    Event[Event] --> Upload[Upload Participants]
    Upload --> File[CSV / XLS / XLSX / XLSM]
    File --> Validate[Backend Validation]
    Validate --> Duplicates[Check Duplicates]
    Duplicates --> Store[Store Participants]
```

Each participant record contains approximately:

| Field               | Purpose                             |
| ------------------- | ----------------------------------- |
| `id`                | Participant identifier              |
| `event_id`          | Parent event                        |
| `organization_id`   | Tenant boundary                     |
| `name`              | Participant name                    |
| `email`             | Delivery and enrollment email       |
| `enrollment_status` | Invitation/consent/enrollment state |
| `delivery_status`   | Gallery delivery state              |

## 10. Face enrollment email

After participants are imported, FDX creates an individual secure enrollment link and sends it by email.

```mermaid
flowchart LR
    Participant[Participant] --> Token[Generate Secure Enrollment Token]
    Token --> URL[Generate Unique URL]
    URL --> Email[Send Enrollment Email]
```

Example link:

```text
https://fdx.app/enroll/x82hd82ks9
```

Example email content:

> Photos from GDG DevFest are being processed. To find photographs containing you, please verify your face using the secure link below. **Find My Photos**

Development can use the persistent email outbox. Production delivery uses Resend or AWS SES credentials.

## 11. Attendee face capture workflow

The participant does not need an FDX account. The secure enrollment token authorizes only the intended enrollment flow.

```mermaid
flowchart TD
    Email[Enrollment Email] --> Link[Secure Link]
    Link --> Page[Participant Verification Page]
    Page --> Camera[Camera Permission]
    Camera --> Selfie[Take Selfie]
    Selfie --> Confirm[Confirm Photo]
    Confirm --> Consent[Record Consent]
    Consent --> Submit[Submit]
    Submit --> Detect[RetinaFace Detection]
    Detect --> Align[Face Alignment]
    Align --> Embed[AdaFace Embedding]
    Embed --> Vector[512-dimensional Embedding]
    Vector --> Store[Store Securely]
```

The current implementation uses RetinaFace R50 for detection and AdaFace IR101 for identity matching through ONNX Runtime. This workflow builds on that recognition pipeline rather than replacing it.

## 12. Event photo upload

The Organization Admin uploads the photographer's event folder as files, a browser-selected folder, a ZIP archive, or a batch upload.

Example folder:

```text
DevFest2026/
├── IMG_001.jpg
├── IMG_002.jpg
├── IMG_003.jpg
├── IMG_004.jpg
└── ...
```

```mermaid
flowchart LR
    Admin[Organization Admin] --> Event[Event]
    Event --> Upload[Upload Event Photos]
    Upload --> Input[Files / Folder / ZIP / Batch]
    Input --> Service[Upload Service]
    Service --> Storage[Private Object Storage]
    Service --> Metadata[Database Metadata]
```

The database stores metadata such as `event_id`, `photo_id`, `storage_key`, `upload_time`, and `processing_status`. Image objects normally live in object storage:

```text
organizations/
└── org_001/
    └── events/
        └── event_023/
            ├── original/
            └── thumbnails/
```

Originals and thumbnails must be served securely rather than exposed as public objects.

## 13. Processing pipeline

When upload completes, FDX creates asynchronous processing jobs. Kafka is the primary job transport, with worker-side processing and durable application state.

```mermaid
flowchart TD
    Upload[Upload Complete] --> Jobs[Create Processing Jobs]
    Jobs --> Kafka[Kafka / Queue]
    Kafka --> Worker[ML Worker]
    Worker --> Photo[Load Photo]
    Photo --> Retina[RetinaFace]
    Retina --> Faces[Detect Faces]
    Faces --> Align[Crop + Align]
    Align --> Ada[AdaFace]
    Ada --> Embeddings[Generate Face Embeddings]
    Embeddings --> Persist[Store detections and event-scoped unique face IDs]
    Persist --> Link[Link unique faces to their photos]
    Link --> Compare[Compare with Persisted Participant Embeddings]
    Compare --> Score[Similarity Score]
```

Each successfully processed photo retains its face embeddings, bounding boxes, landmarks, quality measurements, and detector/embedder versions in PostgreSQL. Compatible appearances are grouped under an event-scoped UUID in `unique_faces`; `unique_face_photos` records every photo containing that cluster. New selfies use this persisted index without rerunning detection or recognition on processed event photos. Explicit photo reprocessing remains available for retries or model changes.

## 14. Face matching

Participant enrollment embeddings are compared with stored face embeddings in the same event and embedding-model version. A new selfie requires one inference request to produce its embedding. Gallery reads use persisted matches and require no inference.

```mermaid
flowchart TD
    Selfie[Participant Selfie] --> ParticipantEmbedding[Participant Embedding]
    Database[(Persisted Event Face Index)] --> FaceEmbeddings[Compatible Stored Face Embeddings]
    ParticipantEmbedding --> Compare[Cosine Similarity Comparison]
    FaceEmbeddings --> Compare
    Compare --> Decision{Meets confidence policy?}
    Decision -->|Match| Assign[Assign Photo to Participant]
    Decision -->|No match| Unknown[Unknown Face]
```

The output can associate many photos with one participant:

```text
Dijo
├── IMG_001.jpg
├── IMG_018.jpg
├── IMG_052.jpg
└── IMG_103.jpg

John
├── IMG_002.jpg
├── IMG_010.jpg
└── IMG_088.jpg
```

Multiple participants can naturally appear in the same photograph, so a photo can have multiple participant matches.

## 15. Confidence handling

Only matches that meet the configured similarity threshold, face-quality rules, and separation from the runner-up participant enter a private gallery:

```mermaid
flowchart LR
    Score[Similarity Score] --> Policy{Threshold, quality and runner-up checks pass?}
    Policy -->|Yes| Auto[Automatically Match]
    Policy -->|No| Unknown[Unmatched or Rejected]
```

The defaults require cosine similarity of at least 0.86 and a runner-up margin of 0.10; low-resolution faces add 0.05 to the similarity requirement. Similarity thresholds must be calibrated with actual camera and event data. Similarity scores are not identity probabilities. Clustering thresholds group appearances; individual detections still pass the gallery admission rules.

## 16. Results dashboard

An event dashboard should summarize upload, enrollment, processing, matching, and delivery. Example metrics:

| Metric               | Example value |
| -------------------- | ------------: |
| Photos uploaded      |         3,482 |
| Faces detected       |         8,920 |
| Participants         |           672 |
| Faces submitted      |           601 |
| Participants matched |           574 |
| Unmatched            |            27 |
| Emails delivered     |           548 |
| Processing           |            26 |

The event advances through:

```mermaid
flowchart LR
    Uploaded --> Processing --> Matching --> Complete{All uploads and photos complete?}
    Complete -->|Yes| Policy{Automatic sending enabled?}
    Policy -->|No| Approval[Organization admin approval]
    Policy -->|Yes| Queued[Gallery emails queued]
    Approval --> Queued --> Sent[Gallery emails sent]
```

Event-level results may be represented across dashboard pages, but together they must expose the complete event state and the metrics above.

## 17. Showing photos to participants

After a participant submits a selfie, FDX shows eligible matches directly on the enrollment page. The original enrollment link can be reopened until its displayed expiry. Gallery result emails are sent only after every upload and face-processing job completes successfully, followed by organization administrator approval or the event's optional automatic-send policy. New events default to manual approval.

```mermaid
flowchart TD
    Participant[Participant] --> Found[Matched Photos Found]
    Found --> Gallery[Render Inline Private Gallery]
    Gallery --> Open[Reopen Enrollment Link Before Expiry]
    Open --> Secure[Secure FDX Results]
    Secure --> Selected[Download Selected]
    Secure --> All[Download All]
```

The participant sees a private grid of matched photographs on the same page, with per-photo download actions.

Enrollment and gallery links use their configured expiry. Originals and thumbnails remain protected behind participant-scoped access checks. New uploads or processing attempts clear prior approval and pause queued gallery emails; failed or cancelled photos require a successful retry before delivery.

## 18. Full participant workflow

This is the primary end-to-end product sequence. Participant enrollment and event-photo upload can happen independently; ML processing joins them before delivery.

```mermaid
sequenceDiagram
    actor Admin as Organization Admin
    participant API as FDX API
    participant Email as Email Service
    actor Attendee as Participant
    participant Storage as Object Storage
    participant Queue as Kafka / Queue
    participant ML as ML Worker

    Admin->>API: Create event
    Admin->>API: Upload participant list (name + email)
    API->>Email: Send secure enrollment invitation
    Email-->>Attendee: Enrollment link
    Attendee->>API: Consent and submit selfie
    API->>ML: Detect, align, and embed selfie
    ML-->>API: Store participant embedding
    Admin->>API: Upload event photos
    API->>Storage: Store originals and thumbnails
    API->>Queue: Create processing jobs
    Queue->>ML: Process event photos
    ML->>ML: Detect faces and generate embeddings
    ML->>API: Store confidence-scored matches
    API->>API: Confirm all uploads and processing complete
    alt Manual approval (default)
        Admin->>API: Approve gallery emails
    else Automatic sending enabled
        API->>API: Apply event automatic-send policy
    end
    API->>Email: Queue private gallery result emails
    Email-->>Attendee: Private gallery link
    Attendee->>API: View matched photos on enrollment page
    Attendee->>API: Reopen or download before link expiry
```

## 19. Recommended layered architecture

The system is easiest to understand as horizontal layers instead of placing Redis, email, Kafka, ML, Docker, and AWS at the same architectural level.

```mermaid
flowchart TB
    subgraph Identity[Authentication and Authorization]
        Login[Single Login] --> Session[JWT / Session]
        Session --> Resolver{Role Resolver}
        Resolver --> SA[Super Admin]
        Resolver --> OA[Organization Admin]
        Resolver --> ST[Restricted Staff]
    end

    subgraph Frontends[React + Vite Frontends]
        AdminUI[Admin<br/>Dashboard · Organizations · Users<br/>Storage · Retention · System Logs]
        OrgUI[Organization<br/>Dashboard · Events · Participants<br/>Uploads · Processing · Matches<br/>Deliveries · Logs · Settings]
        PublicUI[Token-scoped Participant<br/>Enrollment · Private Gallery]
    end

    SA --> AdminUI
    OA --> OrgUI
    ST --> OrgUI
    SecureToken[Enrollment / Gallery Token] --> PublicUI

    AdminUI --> Nginx
    OrgUI --> Nginx
    PublicUI --> Nginx

    subgraph Edge[Edge and Routing]
        Nginx[NGINX Reverse Proxy<br/>Routing · Upload Limits · Rate Limiting]
    end

    Nginx --> API

    subgraph Application[FastAPI Application]
        API[Auth · Organizations · Users · Events<br/>Participants · Uploads · Galleries<br/>Notifications · Retention · Audit Logs]
        Worker[Background Worker]
    end

    API --> Postgres[(PostgreSQL<br/>Source of Truth)]
    API --> Redis[(Redis<br/>Rate Limits + Health Cache)]
    API --> Kafka[(Kafka<br/>Processing Jobs)]
    Kafka --> Worker

    subgraph FaceProcessing[Face Processing]
        Worker --> Detect[RetinaFace Detection]
        Detect --> Align[Crop + Align]
        Align --> Recognize[AdaFace Embedding]
        Recognize --> Match[Confidence-scored Matching]
    end

    API --> Storage[(Private S3 / Object Storage<br/>Originals + Thumbnails)]
    Worker --> Storage
    API --> Mail[Resend / AWS SES<br/>Enrollment + Result Email]
    API --> Retention[Scheduled Retention<br/>Expiry + Cleanup Jobs]

    subgraph Runtime[Runtime and Deployment]
        Docker[Docker Containers]
        AWS[AWS<br/>ALB · EC2 · RDS · ElastiCache<br/>MSK · S3/Glacier · SES · Lambda · IAM]
        Docker --> AWS
    end
```

### Layer responsibilities

| Layer                 | Responsibility                                                                     |
| --------------------- | ---------------------------------------------------------------------------------- |
| Authentication        | One login, JWT/session issuance, role and tenant resolution                        |
| Admin frontend        | Global platform, organization, quota, retention, and health management             |
| Organization frontend | Events, participants, uploads, processing, matches, deliveries, logs, and settings |
| NGINX                 | Routing, upload controls, reverse proxying, and rate limiting                      |
| FastAPI               | Auth, tenancy, requests, metadata, orchestration, and secure media endpoints       |
| PostgreSQL            | Authoritative application state and durable job fallback                           |
| Redis                 | Login rate limiting and health caching                                             |
| Kafka                 | Asynchronous event-photo processing jobs                                           |
| Face processing       | RetinaFace detection, alignment, AdaFace embeddings, and matching                  |
| External services     | Private object storage, email delivery, retention, and cleanup                     |
| Deployment            | Docker locally and the AWS production infrastructure stack                         |

## 20. Required terminology and diagram corrections

The old conceptual flow:

```text
FDX → JWT → Admin Login / College Login
```

must be represented as:

```text
FDX → Single Login → Authentication → JWT → Role Resolution
                                            ├── SUPER_ADMIN
                                            ├── ORG_ADMIN
                                            └── STAFF (restricted)
```

Apply these terminology rules everywhere:

- Replace **College Login** with **Organization Dashboard — College / Company**.
- Replace **Students** with **Participants**.
- Use **Organization** as the backend, API, JWT, storage, Kafka, and permission concept.
- The frontend may display **College** or **Company** according to `organization.type`.

## 21. Permission model

The clean permission model is:

| Function                     |  Super Admin   | Organization Admin |         Staff          |
| ---------------------------- | :------------: | :----------------: | :--------------------: |
| Login                        |       ✓        |         ✓          |           ✓            |
| Create organizations         |       ✓        |         —          |           —            |
| Delete/suspend organizations |       ✓        |         —          |           —            |
| Set storage quotas           |       ✓        |         —          |           —            |
| Set retention policy         |       ✓        |         —          |           —            |
| Create organization admins   |       ✓        |         —          |           —            |
| View global system stats     |       ✓        |         —          |           —            |
| Create events                |       —        |         ✓          |   Permission-scoped    |
| Upload participants          |       —        |         ✓          |   Permission-scoped    |
| Upload event photos          |       —        |         ✓          |     ✓ when granted     |
| Process faces                |       —        |         ✓          |     ✓ when granted     |
| View matches                 |       —        |         ✓          | Read-only when granted |
| Send participant emails      |       —        |         ✓          |    — unless granted    |
| View organization logs       | Limited/global |         ✓          | Read-only when granted |
| Delete event                 |    Optional    |         ✓          |           —            |

Staff permissions are optional extensions to the minimum `super_admin`/`org_admin` model. Every permitted Staff action remains tenant-scoped.

## 22. Core database structure

FDX does not need dozens of entities to express its core domain. The principal relationship is:

```mermaid
erDiagram
    ORGANIZATION ||--o{ USER : has
    ORGANIZATION ||--o{ EVENT : owns
    EVENT ||--o{ PARTICIPANT : includes
    PARTICIPANT ||--o| FACE_ENROLLMENT : submits
    EVENT ||--o{ PHOTO : contains
    EVENT ||--o{ UNIQUE_FACE : indexes
    PHOTO ||--o{ FACE_DETECTION : produces
    UNIQUE_FACE o|--o{ FACE_DETECTION : groups
    UNIQUE_FACE ||--o{ UNIQUE_FACE_PHOTO : appears_in
    PHOTO ||--o{ UNIQUE_FACE_PHOTO : contains
    FACE_DETECTION ||--o| FACE_MATCH : scores
    PARTICIPANT ||--o{ FACE_MATCH : receives
    PHOTO ||--o{ FACE_MATCH : appears_in
    PARTICIPANT ||--o{ DELIVERY : receives
    EVENT ||--o{ PROCESSING_JOB : schedules
    ORGANIZATION ||--o{ AUDIT_LOG : records
```

Core relational tables:

```text
organizations
users
events
participants
face_enrollments
photos
face_detections
unique_faces
unique_face_photos
face_matches
deliveries
audit_logs
processing_jobs
```

All tenant-owned records must retain an organization relationship directly or through a securely validated parent relationship.

## 23. FDX business workflow in one sentence

> An organization creates an event → uploads attendee identities and event photographs → FDX securely enrolls attendees' faces → processes the event gallery → identifies each attendee across the photographs → privately delivers each attendee only the photographs containing them.

The Super Admin sits one level above this workflow and manages organizations, users, storage, retention policies, account expiry, auditability, and platform health.

The architecture fits the existing codebase: React/Vite provides role-scoped Super Admin and Organization dashboards; FastAPI owns authentication and workflow orchestration; PostgreSQL, Redis, and Kafka provide persistence, caching/rate limiting, and job delivery; RetinaFace/AdaFace provides local face processing; private storage and email services provide delivery; Docker and AWS provide runtime and deployment.

The essential architectural rule is to remove **College** as a first-class backend concept and use **Organization** everywhere. College or Company is presentation determined by `organization.type`; APIs, database schemas, JWT claims, storage keys, Kafka messages, and permissions stay identical for both.
