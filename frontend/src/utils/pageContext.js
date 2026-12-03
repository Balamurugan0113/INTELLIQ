// frontend/src/utils/pageContext.js
import { getEvents, getPosters, getAchievements } from '../services/dataService';
import {
  ACADEMIC_COORDINATORS,
  STAFF_COORDINATORS_BY_BATCH,
  BOARD_MEMBERS_BY_BATCH
} from '../data/membersData';

/**
 * Cleanly normalizes whitespace from extracted DOM text nodes.
 */
function cleanText(raw = '') {
  return String(raw).replace(/\s+/g, ' ').trim();
}

/**
 * Extracts rendered text and key links for a given DOM element selector.
 */
function extractSectionSnapshot(selector, title) {
  if (typeof document === 'undefined') return null;
  const el = document.querySelector(selector);
  if (!el) return null;

  const text = cleanText(el.innerText || el.textContent || '');
  const links = Array.from(el.querySelectorAll('a[href]'))
    .map(a => ({
      label: cleanText(a.innerText || a.getAttribute('aria-label') || ''),
      href: a.getAttribute('href')
    }))
    .filter(l => l.href && l.href !== '#' && !l.href.startsWith('#'));

  return {
    id: selector,
    title,
    text,
    links: links.slice(0, 15)
  };
}

/**
 * Collects currently rendered member cards from DOM in case API updated them live.
 */
function extractDomMembersSnapshot() {
  if (typeof document === 'undefined') return null;
  const membersRoot = document.getElementById('members');
  if (!membersRoot) return null;

  const activeBatchBtn = membersRoot.querySelector('.batch-btn.active');
  const activeBatch = activeBatchBtn
    ? cleanText(activeBatchBtn.textContent).replace(/^Batch\s+/i, '')
    : null;

  const academicCards = Array.from(membersRoot.querySelectorAll('.academic-card')).map(card => ({
    name: cleanText(card.querySelector('.academic-name')?.textContent),
    position: cleanText(card.querySelector('.academic-position-badge')?.textContent),
    message: cleanText(card.querySelector('.academic-message')?.textContent)
  })).filter(c => c.name);

  const staffCards = Array.from(membersRoot.querySelectorAll('.staff-card')).map(card => ({
    name: cleanText(card.querySelector('.staff-name')?.textContent),
    position: cleanText(card.querySelector('.staff-position')?.textContent)
  })).filter(c => c.name);

  const boardCards = Array.from(membersRoot.querySelectorAll('.member-card')).map(card => ({
    name: cleanText(card.querySelector('.member-name-neon')?.textContent),
    role: cleanText(card.querySelector('.member-role-glass')?.textContent)
  })).filter(c => c.name);

  return {
    activeBatch,
    academicCards,
    staffCards,
    boardCards
  };
}

/**
 * Extracts a live, comprehensive snapshot of ALL information currently present
 * on the INTELLIQ website (both rendered DOM sections and live state stores).
 * Zero static Q&A answers — everything comes strictly from the live page.
 */
export function extractLivePageContext() {
  const domSections = [
    extractSectionSnapshot('#home', 'Hero & Association Overview'),
    extractSectionSnapshot('#about', 'About INTELLIQ'),
    extractSectionSnapshot('#vision', 'Vision & Mission'),
    extractSectionSnapshot('#contact', 'Contact & Campus Location'),
    extractSectionSnapshot('#collaborators', 'Our Collaborators'),
    extractSectionSnapshot('footer', 'Footer Links & Info')
  ].filter(Boolean);

  const events = getEvents().map(e => ({
    id: e.id,
    title: e.title,
    type: e.type,
    date: e.date,
    time: e.time,
    venue: e.venue,
    description: e.description,
    fullDetails: e.fullDetails,
    photoCount: Array.isArray(e.images) ? e.images.length : 0
  }));

  const posters = getPosters().map(p => ({
    id: p.id,
    title: p.title,
    category: p.category,
    date: p.date,
    description: p.description || '',
    fullDetails: p.fullDetails || ''
  }));

  const achievements = getAchievements();
  const domMembers = extractDomMembersSnapshot();

  // Merge active DOM board/staff lists in case backend API returned updated members
  const staffByBatch = { ...STAFF_COORDINATORS_BY_BATCH };
  const boardByBatch = { ...BOARD_MEMBERS_BY_BATCH };
  if (domMembers?.activeBatch) {
    if (domMembers.staffCards?.length > 0) {
      staffByBatch[domMembers.activeBatch] = domMembers.staffCards;
    }
    if (domMembers.boardCards?.length > 0 && domMembers.boardCards.length >= (boardByBatch[domMembers.activeBatch]?.length || 0)) {
      // Preserve social URLs if names match
      const existingByName = Object.fromEntries(
        (boardByBatch[domMembers.activeBatch] || []).map(m => [cleanText(m.name).toLowerCase(), m])
      );
      boardByBatch[domMembers.activeBatch] = domMembers.boardCards.map(c => ({
        ...(existingByName[cleanText(c.name).toLowerCase()] || {}),
        name: c.name,
        role: c.role
      }));
    }
  }

  return {
    pageTitle: typeof document !== 'undefined' ? document.title : 'INTELLIQ',
    pageUrl: typeof window !== 'undefined' ? window.location.href : '',
    extractedAt: new Date().toISOString(),
    sections: domSections,
    events,
    posters,
    achievements: {
      totalPhotos: achievements.length,
      galleryType: 'Continuous photo marquee of student achievements & milestones'
    },
    members: {
      activeSelectedBatch: domMembers?.activeBatch || '2026-27',
      academicCoordinators: domMembers?.academicCards?.length
        ? domMembers.academicCards
        : ACADEMIC_COORDINATORS.map(({ name, position, message }) => ({ name, position, message })),
      staffCoordinatorsByBatch: Object.fromEntries(
        Object.entries(staffByBatch).map(([batch, list]) => [
          batch,
          list.map(({ name, position }) => ({ name, position }))
        ])
      ),
      boardMembersByBatch: Object.fromEntries(
        Object.entries(boardByBatch).map(([batch, list]) => [
          batch,
          list.map(({ name, role, linkedin, github }) => ({
            name,
            role,
            ...(linkedin ? { linkedin } : {}),
            ...(github ? { github } : {})
          }))
        ])
      )
    },
    supportDonation: {
      title: 'Support INTELLIQ',
      upiId: 'ammugowrir@oksbi',
      instructions: 'Scan the UPI QR code in the Support modal (hero section) using Google Pay, PhonePe, or Paytm.'
    }
  };
}
