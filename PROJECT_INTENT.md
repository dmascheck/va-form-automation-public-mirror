# VA Form Automation — Project Intent

**Version:** 1.0 | **Created:** 2026-05-11 | **Status:** Active Development
**Stakeholder:** Angela Gant Curtis (AGC), Department of Veterans Affairs
**Owner:** Dan Mascheck, Microsoft Senior Cloud Solution Architect

## What This Is

A production-quality demo that shows the VA how AI can eliminate manual form-filling for veterans. A veteran logs into a VA.gov-styled portal, their profile data is pre-populated, and an AI assistant named Sarah guides them through VA Form 21-0966 (Intent to File a Claim) one question at a time. The form fills visually in real time. On completion, Sarah generates a filled PDF, schedules a C&P exam, sends email confirmation, and displays the VBA intake record — proving end-to-end data flow.

## Business Value

- **Veteran experience:** Zero manual data entry for information the VA already has
- **Processing speed:** Form completion in under 5 minutes via guided AI conversation
- **Accuracy:** AI-validated fields eliminate common filing errors
- **End-to-end proof:** Data flows from veteran profile → conversation → PDF → VBA intake system

## Key Features

1. Pre-populated veteran profile from simulated VA data store
2. Sarah AI agent (GPT-4o) — empathetic, one-question-at-a-time guidance
3. Split-screen UI: chat left, live form filling right
4. PDF generation (VA Form 21-0966, 75 mapped fields)
5. C&P exam appointment scheduling
6. Email confirmation via Azure Communication Services
7. VBA intake record display on submission

## Domain

Healthcare / VA

## Maturity

Demo / POC — production-quality code, simulated backends

## Tech Stack

- Frontend: React + Vite + TypeScript, Azure Static Web Apps
- AI: Azure OpenAI GPT-4o via AIProjectClient (Azure AI Projects SDK)
- Backend: Python 3.11 Azure Functions v2
- PDF: pdfrw library (75 fields mapped)
- Database: Azure Cosmos DB NoSQL (3 containers)
- Storage: Azure Blob Storage (PDF output)
- Email: Azure Communication Services
- IaC: Bicep

## Azure Resources

- Subscription: `b94b0024-67c8-4124-9bea-73644a0b4a0c` (non-MCAPS)
- Resource Group: `rg-va-form-automation-dev`
- Location: East US 2

## Scope Exclusions

- No voice/speech (Phase 2)
- No real VA system integration (simulated)
- No MCAPS constraints (commercial Azure)
- No OAuth/Azure AD B2C (simple username/password)
- No mobile-first design (desktop demo)
- Only VA Form 21-0966 in Phase 1
