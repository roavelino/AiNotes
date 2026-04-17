import React from "react";
import type { Meeting } from "../types";
import type { SearchResult } from "../api";

interface Props {
  meetings: Meeting[];
  selectedId: number | null;
  onSelect: (id: number) => void;
  onNewMeeting: () => void;
  onDelete: (id: number) => void;
  loading: boolean;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  searchResults: SearchResult[] | null;
  isSearching: boolean;
  onSearchSelect: (meetingId: number) => void;
}

const STATUS_LABEL: Record<string, string> = {
  created: "New",
  recording: "Recording",
  recorded: "Recorded",
  transcribed: "Transcribed",
};

const STATUS_CLASS: Record<string, string> = {
  created: "status-new",
  recording: "status-recording",
  recorded: "status-recorded",
  transcribed: "status-transcribed",
};

function formatDate(iso: string): string {
  try {
    const d = new Date(iso + "Z");
    return d.toLocaleString(undefined, {
      year: "numeric",
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function MeetingList({
  meetings,
  selectedId,
  onSelect,
  onNewMeeting,
  onDelete,
  loading,
  searchQuery,
  onSearchChange,
  searchResults,
  isSearching,
  onSearchSelect,
}: Props) {
  const [confirmId, setConfirmId] = React.useState<number | null>(null);

  const handleDeleteClick = (e: React.MouseEvent, id: number) => {
    e.stopPropagation();
    setConfirmId(id);
  };

  const handleConfirm = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (confirmId !== null) {
      onDelete(confirmId);
      setConfirmId(null);
    }
  };

  const handleCancel = (e: React.MouseEvent) => {
    e.stopPropagation();
    setConfirmId(null);
  };

  const showSearch = searchQuery.trim().length > 0;

  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <h1 className="app-title">AiNotes</h1>
        <button className="btn btn-primary btn-sm" onClick={onNewMeeting}>
          + New Meeting
        </button>
      </div>

      {/* Search bar */}
      <div className="search-bar">
        <input
          type="text"
          className="search-input"
          placeholder="Search meetings..."
          value={searchQuery}
          onChange={(e) => onSearchChange(e.target.value)}
        />
        {searchQuery && (
          <button className="search-clear" onClick={() => onSearchChange("")}>
            ×
          </button>
        )}
      </div>

      <div className="sidebar-list">
        {/* Search results */}
        {showSearch ? (
          <>
            {isSearching && <div className="sidebar-empty">Searching...</div>}
            {searchResults && searchResults.length === 0 && !isSearching && (
              <div className="sidebar-empty">No results for "{searchQuery}"</div>
            )}
            {searchResults &&
              searchResults.map((r) => (
                <div
                  key={r.meeting_id}
                  className={`meeting-item search-result ${selectedId === r.meeting_id ? "selected" : ""}`}
                  onClick={() => onSearchSelect(r.meeting_id)}
                >
                  <div className="meeting-item-body">
                    <div
                      className="meeting-item-title"
                      dangerouslySetInnerHTML={{ __html: r.title_match || r.title }}
                    />
                    {r.content_match && (
                      <div
                        className="search-snippet"
                        dangerouslySetInnerHTML={{ __html: r.content_match }}
                      />
                    )}
                    <div className="meeting-item-meta">
                      <span className={`status-badge ${STATUS_CLASS[r.status] ?? "status-new"}`}>
                        {STATUS_LABEL[r.status] ?? r.status}
                      </span>
                      <span className="meeting-item-date">{formatDate(r.created_at)}</span>
                    </div>
                  </div>
                </div>
              ))}
          </>
        ) : (
          <>
            {/* Normal meeting list */}
            {loading && <div className="sidebar-empty">Loading...</div>}
            {!loading && meetings.length === 0 && (
              <div className="sidebar-empty">
                No meetings yet.<br />
                Click <strong>+ New Meeting</strong> to get started.
              </div>
            )}
            {meetings.map((m) => (
              <div
                key={m.id}
                className={`meeting-item ${selectedId === m.id ? "selected" : ""}`}
                onClick={() => onSelect(m.id)}
              >
                <div className="meeting-item-body">
                  <div className="meeting-item-title">{m.title}</div>
                  <div className="meeting-item-meta">
                    <span className={`status-badge ${STATUS_CLASS[m.status] ?? "status-new"}`}>
                      {STATUS_LABEL[m.status] ?? m.status}
                    </span>
                    <span className="meeting-item-date">{formatDate(m.created_at)}</span>
                  </div>
                </div>
                {confirmId === m.id ? (
                  <div className="meeting-delete-confirm" onClick={(e) => e.stopPropagation()}>
                    <span className="meeting-delete-confirm-text">Apagar?</span>
                    <button className="btn-confirm-yes" onClick={handleConfirm}>Sim</button>
                    <button className="btn-confirm-no" onClick={handleCancel}>Não</button>
                  </div>
                ) : (
                  <button
                    className="meeting-delete-btn"
                    title="Apagar reunião"
                    onClick={(e) => handleDeleteClick(e, m.id)}
                  >
                    🗑
                  </button>
                )}
              </div>
            ))}
          </>
        )}
      </div>
    </aside>
  );
}
