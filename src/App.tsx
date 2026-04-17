import React, { useState, useEffect, useCallback } from "react";
import { MeetingList } from "./components/MeetingList";
import { MeetingDetail } from "./components/MeetingDetail";
import { NewMeetingModal } from "./components/NewMeetingModal";
import { listMeetings, createMeeting, deleteMeeting, searchMeetings } from "./api";
import type { SearchResult } from "./api";
import type { Meeting } from "./types";
import "./App.css";

export default function App() {
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [showNewModal, setShowNewModal] = useState(false);
  const [loading, setLoading] = useState(false);

  // Search state
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<SearchResult[] | null>(null);
  const [isSearching, setIsSearching] = useState(false);

  const fetchMeetings = useCallback(async () => {
    setLoading(true);
    try {
      const list = await listMeetings();
      setMeetings(list);
    } catch (e) {
      console.error("Failed to list meetings:", e);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchMeetings();
  }, [fetchMeetings]);

  // Debounced search
  useEffect(() => {
    if (!searchQuery.trim()) {
      setSearchResults(null);
      return;
    }
    const timer = setTimeout(async () => {
      setIsSearching(true);
      try {
        const results = await searchMeetings(searchQuery.trim());
        setSearchResults(results);
      } catch (e) {
        console.error("Search failed:", e);
        setSearchResults([]);
      } finally {
        setIsSearching(false);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  const handleCreateMeeting = async (title: string) => {
    const m = await createMeeting(title);
    await fetchMeetings();
    setSelectedId(m.id);
  };

  const handleDeleteMeeting = async (id: number) => {
    await deleteMeeting(id);
    if (selectedId === id) setSelectedId(null);
    await fetchMeetings();
  };

  const handleSearchSelect = (meetingId: number) => {
    setSelectedId(meetingId);
    setSearchQuery("");
    setSearchResults(null);
  };

  const selectedMeeting = meetings.find((m) => m.id === selectedId) ?? null;

  return (
    <div className="app-layout">
      <MeetingList
        meetings={meetings}
        selectedId={selectedId}
        onSelect={setSelectedId}
        onNewMeeting={() => setShowNewModal(true)}
        onDelete={handleDeleteMeeting}
        loading={loading}
        searchQuery={searchQuery}
        onSearchChange={setSearchQuery}
        searchResults={searchResults}
        isSearching={isSearching}
        onSearchSelect={handleSearchSelect}
      />
      <div className="content-area">
        {selectedMeeting ? (
          <MeetingDetail
            key={selectedMeeting.id}
            meeting={selectedMeeting}
            onMeetingUpdated={fetchMeetings}
          />
        ) : (
          <div className="empty-state">
            <div className="empty-icon">🎙️</div>
            <h2>Welcome to AiNotes</h2>
            <p>Select a meeting from the sidebar or create a new one to get started.</p>
            <button className="btn btn-primary" onClick={() => setShowNewModal(true)}>
              + New Meeting
            </button>
          </div>
        )}
      </div>
      {showNewModal && (
        <NewMeetingModal
          onClose={() => setShowNewModal(false)}
          onCreate={handleCreateMeeting}
        />
      )}
    </div>
  );
}
