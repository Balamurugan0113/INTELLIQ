import React, { useState, useEffect, useRef, useCallback } from 'react';
import { FaRobot, FaTimes, FaPaperPlane, FaTrash, FaEnvelope, FaCheckCircle, FaMagic } from 'react-icons/fa';
import { extractLivePageContext } from '../utils/pageContext';
import { subscribeData } from '../services/dataService';
import './OverlayControls.css';

const DEFAULT_INSTABOX_AI_URL = 'https://8085-agrdz2xqha3rmzbcgsidhqbsbe.instabox.tech';
const AI_AGENT_URL = (import.meta.env.VITE_AI_AGENT_URL || DEFAULT_INSTABOX_AI_URL).replace(/\/+$/, '');

// Helper to get formatted time
const getTime = () => new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });

const createInitialMessage = () => ({
  role: 'bot',
  text: `👋 **Welcome to INTELLIQ AI!**\n\nI am connected live to the INTELLIQ help desk server on **instabox.sh** and answer strictly from what is currently on this website.\n\nAsk me anything about **Events, Members, Vision & Mission, Posters, Achievements, Support, or Contact** — or share your **Name, Email, College** for transcript logs.`,
  time: getTime()
});

/**
 * Checks if the message is an explicit profile registration (e.g. "Bala, bala@gmail.com, Info Institute").
 * Never intercepts real questions as a profile string.
 */
function parseExplicitProfile(text) {
  const trimmed = text.trim();
  if (!trimmed || trimmed.includes('?')) return null;

  const emailMatch = trimmed.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i);
  const parts = trimmed.split(',').map(p => p.trim()).filter(Boolean);

  if (emailMatch && parts.length >= 2) {
    return {
      name: parts[0].replace(emailMatch[0], '').trim() || 'Website Visitor',
      email: emailMatch[0],
      college: parts[2] || 'Info Institute of Engineering'
    };
  }

  if (emailMatch && trimmed.length < 120) {
    const remaining = trimmed.replace(emailMatch[0], '').replace(/[,-]/g, ' ').trim();
    if (remaining && remaining.split(/\s+/).length <= 5) {
      return {
        name: remaining,
        email: emailMatch[0],
        college: 'Info Institute of Engineering'
      };
    }
  }

  return null;
}

export default function ChatbotUI({ open, onClose, apiBase = '' }) {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState('');
  const [userProfile, setUserProfile] = useState(null);
  const [isTyping, setIsTyping] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [emailSent, setEmailSent] = useState(false);
  const [serverStatus, setServerStatus] = useState('checking'); // 'checking' | 'online' | 'offline'

  const chatBodyRef = useRef(null);
  const inputRef = useRef(null);
  const streamAbortRef = useRef(null);

  // Load saved profile and chat history
  useEffect(() => {
    const savedProfile = localStorage.getItem('intelliq_user_profile');
    const savedChat = localStorage.getItem('intelliq_chat_history');

    if (savedProfile) {
      try {
        setUserProfile(JSON.parse(savedProfile));
      } catch {
        // ignore invalid saved profile
      }
    }

    if (savedChat) {
      try {
        const parsed = JSON.parse(savedChat);
        setMessages(Array.isArray(parsed) && parsed.length > 0 ? parsed : [createInitialMessage()]);
      } catch {
        setMessages([createInitialMessage()]);
      }
    } else {
      setMessages([createInitialMessage()]);
    }
  }, []);

  // Persist messages & userProfile
  useEffect(() => {
    if (messages.length > 0) {
      localStorage.setItem('intelliq_chat_history', JSON.stringify(messages));
    }
  }, [messages]);

  useEffect(() => {
    if (userProfile) {
      localStorage.setItem('intelliq_user_profile', JSON.stringify(userProfile));
    }
  }, [userProfile]);

  // Auto scroll chat body
  useEffect(() => {
    if (chatBodyRef.current) {
      chatBodyRef.current.scrollTop = chatBodyRef.current.scrollHeight;
    }
  }, [messages, isTyping, open]);

  // Verify instabox.sh AI server status & push fresh live page context when opened
  const syncLiveContextToServer = useCallback(async () => {
    try {
      const liveContext = extractLivePageContext();
      await fetch(`${AI_AGENT_URL}/api/context`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ page_context: liveContext })
      });
    } catch {
      // silent background sync
    }
  }, []);

  useEffect(() => {
    if (!open) return;

    setTimeout(() => inputRef.current?.focus(), 150);

    let cancelled = false;
    setServerStatus('checking');

    fetch(`${AI_AGENT_URL}/api/health`)
      .then(res => (res.ok ? res.json() : Promise.reject(new Error('Health check failed'))))
      .then(data => {
        if (!cancelled && data?.status === 'ok') {
          setServerStatus('online');
          syncLiveContextToServer();
        } else if (!cancelled) {
          setServerStatus('offline');
        }
      })
      .catch(() => {
        if (!cancelled) setServerStatus('offline');
      });

    return () => {
      cancelled = true;
    };
  }, [open, syncLiveContextToServer]);

  // Whenever live Admin Console updates website data, re-sync page snapshot to instabox.sh
  useEffect(() => {
    return subscribeData(() => {
      syncLiveContextToServer();
    });
  }, [syncLiveContextToServer]);

  const sendMessage = async () => {
    const question = input.trim();
    if (!question || isSending) return;

    const userMsg = { role: 'user', text: question, time: getTime() };
    const updatedMessages = [...messages, userMsg];
    setMessages(updatedMessages);
    setInput('');

    // Capture explicit profile registration only when message actually contains profile details
    if (!userProfile) {
      const parsedProfile = parseExplicitProfile(question);
      if (parsedProfile) {
        setUserProfile(parsedProfile);
        setMessages(prev => [
          ...prev,
          {
            role: 'bot',
            text: `✨ **Welcome, ${parsedProfile.name}!**\nYour details are saved for chat transcripts. Ask me anything about **INTELLIQ**!`,
            time: getTime()
          }
        ]);
        return;
      }
    }

    setIsSending(true);
    setIsTyping(true);

    if (streamAbortRef.current) {
      streamAbortRef.current.abort();
    }
    const controller = new AbortController();
    streamAbortRef.current = controller;

    try {
      const livePageContext = extractLivePageContext();
      const priorHistory = messages.slice(1).slice(-4);
      const requestBody = JSON.stringify({
        message: question,
        history: priorHistory,
        user_profile: userProfile,
        page_context: livePageContext,
        page_url: typeof window !== 'undefined' ? window.location.href : ''
      });

      const response = await fetch(`${AI_AGENT_URL}/api/chat/stream`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: requestBody,
        signal: controller.signal
      });

      if (!response.ok || !response.body) {
        throw new Error(`HTTP ${response.status}`);
      }

      setServerStatus('online');

      // Append an empty bot message once first content token arrives and stream progressively
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      let assembled = '';
      let botInserted = false;
      const botTime = getTime();

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const lines = buffer.split('\n');
        buffer = lines.pop() || '';

        for (const rawLine of lines) {
          const line = rawLine.trim();
          if (!line) continue;
          let evt;
          try {
            evt = JSON.parse(line);
          } catch {
            continue;
          }

          if (evt.type === 'delta' && evt.content) {
            assembled += evt.content;
            if (!botInserted) {
              botInserted = true;
              setIsTyping(false);
              setMessages(prev => [...prev, { role: 'bot', text: assembled, time: botTime }]);
            } else {
              const latestText = assembled;
              setMessages(prev => {
                const copy = [...prev];
                copy[copy.length - 1] = { ...copy[copy.length - 1], text: latestText };
                return copy;
              });
            }
          } else if (evt.type === 'error') {
            throw new Error(evt.detail || 'Stream error');
          }
        }
      }

      if (buffer.trim()) {
        try {
          const evt = JSON.parse(buffer.trim());
          if (evt.type === 'delta' && evt.content) {
            assembled += evt.content;
          }
        } catch {
          // ignore trailing partial line
        }
      }

      if (!botInserted) {
        setMessages(prev => [
          ...prev,
          { role: 'bot', text: assembled || 'No response received from the AI server.', time: botTime }
        ]);
      }
    } catch (err) {
      if (err?.name === 'AbortError') return;
      setServerStatus('offline');
      setMessages(prev => [
        ...prev,
        {
          role: 'bot',
          text: `⚠️ Could not reach the INTELLIQ AI agent on **instabox.sh** right now (${err.message}). Please ensure the instabox.sh sandbox is running, or contact us directly at intelliqassociation@gmail.com.`,
          time: getTime()
        }
      ]);
    } finally {
      if (streamAbortRef.current === controller) {
        streamAbortRef.current = null;
      }
      setIsTyping(false);
      setIsSending(false);
    }
  };

  // Submit full transcript to backend API & email
  const sendFullTranscriptToBackend = () => {
    if (messages.length <= 1) return;

    const transcriptText = messages.map(m => `[${m.time}] ${m.role.toUpperCase()}: ${m.text}`).join('\n\n');
    const uName = userProfile ? userProfile.name : 'Website Visitor';
    const uEmail = userProfile && userProfile.email ? userProfile.email : 'visitor@intelliq.co.in';
    const contactEndpoint = `${apiBase.replace(/\/+$/, '')}/api/contact/`;

    const payload = {
      name: `AI Chat Log - ${uName}`,
      email: uEmail,
      message: `=== INTELLIQ AI FULL CHAT TRANSCRIPT ===\nUser Email: ${uEmail}\n\n${transcriptText}`
    };

    fetch(contactEndpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    })
      .then(res => {
        if (!res.ok) throw new Error('Contact request failed');
        setEmailSent(true);
        setTimeout(() => setEmailSent(false), 4000);
      })
      .catch(() => {
        setEmailSent(false);
      });
  };

  const clearHistory = () => {
    if (streamAbortRef.current) {
      streamAbortRef.current.abort();
      streamAbortRef.current = null;
    }
    setMessages([createInitialMessage()]);
    setUserProfile(null);
    localStorage.removeItem('intelliq_chat_history');
    localStorage.removeItem('intelliq_user_profile');
    setIsTyping(false);
    setIsSending(false);
  };

  // Render inline markdown formatting cleanly (bold, italic, inline code, links)
  const renderInlineTokens = (text) => {
    const tokenRegex = /(\[[^\]]+\]\(https?:\/\/[^\s)]+\)|https?:\/\/[^\s]+|\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`)/g;
    const parts = text.split(tokenRegex);

    return parts.map((part, idx) => {
      if (!part) return null;

      const mdLinkMatch = part.match(/^\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)$/);
      if (mdLinkMatch) {
        return (
          <a key={idx} href={mdLinkMatch[2]} target="_blank" rel="noopener noreferrer" className="chat-link">
            {mdLinkMatch[1]}
          </a>
        );
      }

      if (/^https?:\/\/[^\s]+$/.test(part)) {
        return (
          <a key={idx} href={part} target="_blank" rel="noopener noreferrer" className="chat-link">
            {part}
          </a>
        );
      }

      if (part.startsWith('**') && part.endsWith('**')) {
        return <strong key={idx}>{part.slice(2, -2)}</strong>;
      }

      if (part.startsWith('*') && part.endsWith('*') && part.length > 2) {
        return <em key={idx}>{part.slice(1, -1)}</em>;
      }

      if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
        return <code key={idx} className="chat-inline-code">{part.slice(1, -1)}</code>;
      }

      return part;
    });
  };

  const renderFormattedText = (text) => {
    return String(text || '')
      .split('\n')
      .map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line) return <div key={idx} style={{ height: '4px' }} />;

        if (/^#{1,4}\s+/.test(line)) {
          const headingText = line.replace(/^#{1,4}\s+/, '');
          return (
            <p key={idx} className="chat-line chat-heading-line">
              {renderInlineTokens(headingText)}
            </p>
          );
        }

        const formattedLine = line.replace(/^[-*]\s+/, '• ');
        return (
          <p key={idx} className="chat-line">
            {renderInlineTokens(formattedLine)}
          </p>
        );
      });
  };

  if (!open) return null;

  const statusText =
    serverStatus === 'online'
      ? 'instabox.sh AI'
      : serverStatus === 'checking'
      ? 'Connecting...'
      : 'Offline';

  return (
    <div className="chatbot-window glass-cyber-window">
      {/* HEADER */}
      <div className="chatbot-header">
        <div className="chatbot-header-title">
          <div className="chatbot-avatar-ring"><FaRobot /></div>
          <div>
            <span className="chatbot-header-name">INTELLIQ AI</span>
            <span className={`chatbot-status-online ${serverStatus}`}>
              <span className="online-dot"></span> {statusText}
            </span>
          </div>
        </div>

        <div className="chatbot-header-actions">
          <button onClick={sendFullTranscriptToBackend} className="chatbot-action-btn" title="Send Chat Log to Email">
            <FaEnvelope />
          </button>
          <button onClick={clearHistory} className="chatbot-action-btn" title="Clear History">
            <FaTrash />
          </button>
          <button onClick={onClose} className="chatbot-close-btn" title="Close Chat">
            <FaTimes />
          </button>
        </div>
      </div>

      {/* EMAIL SENT TOAST NOTIFICATION */}
      {emailSent && (
        <div className="chat-toast-banner">
          <FaCheckCircle /> Conversation transcript sent to team &amp; email!
        </div>
      )}

      {/* CHAT BODY */}
      <div className="chatbot-body" ref={chatBodyRef}>
        {messages.map((m, i) => (
          <div key={i} className={`chat-message-row ${m.role}`}>
            {m.role === 'bot' && (
              <div className="chat-bot-avatar">
                <FaMagic size={12} color="#fff" />
              </div>
            )}
            <div className={`chat-bubble ${m.role}`}>
              {renderFormattedText(m.text)}
              <span className="chat-timestamp">{m.time}</span>
            </div>
          </div>
        ))}

        {isTyping && (
          <div className="chat-message-row bot">
            <div className="chat-bot-avatar">
              <FaRobot size={12} color="#fff" />
            </div>
            <div className="typing-indicator">
              <span className="typing-dot"></span>
              <span className="typing-dot"></span>
              <span className="typing-dot"></span>
            </div>
          </div>
        )}
      </div>

      {/* FOOTER */}
      <div className="chatbot-footer">
        <input
          ref={inputRef}
          type="text"
          placeholder="Ask about INTELLIQ events, team, vision, contact..."
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && sendMessage()}
          disabled={isSending}
        />
        <button onClick={sendMessage} className="chatbot-send-btn" aria-label="Send Message" disabled={isSending}>
          <FaPaperPlane size={14} />
        </button>
      </div>
    </div>
  );
}
