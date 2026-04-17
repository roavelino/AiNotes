# Spec Driven Development - AI Meeting Transcription App

## 1. Product Spec

### 1.1 Functional Requirements

RF001 - Create meeting manually  
RF002 - Start recording (mic + system audio)  
RF003 - Persist raw audio files  
RF004 - Stop recording safely  
RF005 - Trigger transcription  
RF006 - Retranscribe with different model  
RF007 - List meetings  
RF008 - View transcript  
RF009 - Store multiple transcription versions  

### 1.2 Non-Functional Requirements

RNF001 - App startup < 3s  
RNF002 - Support 4h continuous recording  
RNF003 - Transcribe 1h audio < 20 min (medium model, target hardware)  
RNF004 - Recover interrupted jobs  

### 1.3 Acceptance Criteria Example

Given a recorded meeting  
When user triggers retranscription  
Then a new transcription entry must be created  

---

## 2. Technical Design

### 2.1 Stack

Frontend:
- Tauri v2
- React + TypeScript

Backend:
- Python 3.13 (target 3.14)
- faster-whisper
- soundcard

Storage:
- SQLite

### 2.2 Architecture

- UI Layer (Tauri)
- Core Service (Python CLI)
- Storage Layer (SQLite)

### 2.3 CLI Contracts

record start  
record stop  
transcribe run --meeting-id  

### 2.4 Data Model

meetings  
recordings  
transcriptions  

---

## 3. Test Spec

### 3.1 Unit Tests

- audio pipeline  
- transcription parsing  

### 3.2 Integration Tests

- recording + storage  
- transcription pipeline  

### 3.3 E2E Tests

- full flow: record → transcribe → view  

### 3.4 Smoke Tests

- app starts  
- recording works  
- transcription works  

---

## 4. Roadmap

v1:
- recording
- transcription
- UI basic

v2:
- diarization
- search

v3:
- optimization

