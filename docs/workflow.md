# Workflow Diagram

```mermaid
flowchart TD
    A[Instagram-style webhook\nDM/comment/lead form] --> N[Normaliser]
    W[Website-style webhook\ncontact/enquiry form] --> N
    N --> I{Webhook event seen before?}
    I -- yes --> IR[Return idempotent replay\nNo duplicate CRM row or message]
    I -- no --> D{Known identity?\nemail / phone / username / external id}
    D -- yes --> M[Merge into existing CRM lead]
    D -- no --> C[Create CRM lead\nstatus: New]
    M --> Q[Set status: Qualifying]
    C --> Q
    Q --> LLM[Structured extraction provider\nLLM or offline fallback]
    LLM --> V{JSON valid schema?}
    V -- malformed/timeout --> R[Repair + retry\nmax 3 attempts]
    R --> V
    V -- valid --> S[(SQLite CRM\nlead + qualification + audit)]
    V -- all failed --> FB[Deterministic fallback extraction\nflagged in audit]
    FB --> S
    S --> SC[Deterministic scoring rubric\nHot / Warm / Cold + confidence]
    SC --> G{Guardrails}
    G -- opt-out --> O[Status: Opted-out\nsuppress all outreach]
    G -- complaint/legal/abuse/human request --> H[Human handover\nhigh priority]
    G -- prompt injection --> H
    G -- low confidence --> H
    G -- Hot --> B[Approved booking template\nconsultation link]
    G -- Warm --> F[Approved clarification template\nmax 2 questions]
    G -- Cold --> P[Park / low-touch nurture\nno immediate spam]
    B --> DL[Delivery adapter\nsimulated in this repo]
    F --> DL
    DL -- success --> FS[Status: Follow-up Sent\nmessage + audit stored]
    DL -- failure after retries --> EQ[Error queue] --> H
    H --> HO[Status: Handed Over\nowner: human-inbox]
    O --> AU[Audit activity]
    P --> AU
    FS --> AU
    IR --> AU

    subgraph Reliability controls
      I
      EQ
      AU[Audit log: input, output, decision, action, model, prompt version]
      RL[Rate cap: max 2 automated messages/lead]
    end
```

## Failure paths

- **Repeated webhook**: `(source,event_id)` primary key causes an idempotent replay response before side effects.
- **Cross-channel duplicate**: identity lookup merges by shared email, phone, username or external id.
- **Malformed LLM output**: JSON extraction/repair, then retry, then deterministic fallback.
- **LLM timeout**: retry with backoff, then fallback; the lead is not lost.
- **Delivery failure**: retry in the delivery adapter; permanent failure enters `error_queue` and creates human handover.
- **CRM lock/write failure**: SQLite operations retry transient locks and use transactions.
