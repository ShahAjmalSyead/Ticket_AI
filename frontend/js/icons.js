// The line icons used on the pages. Each one is the inside of a 24 x 24 SVG.
const ICONS = {
  alert: '<path d="M12 4 2.5 20h19Z" /><path d="M12 10v4m0 3v.01" />',
  back: '<path d="M19 12H5m6-6-6 6 6 6" />',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4Z" /><path d="M10 21h4" />',
  book: '<path d="M5 4h11a3 3 0 0 1 3 3v13H8a3 3 0 0 1-3-3Z" /><path d="M5 17a3 3 0 0 1 3-3h11" />',
  chart: '<path d="M4 20h16" /><path d="M7 16v-5m5 5V6m5 10v-7" />',
  chat: '<path d="M4 5h16v11H10l-5 4v-4H4Z" /><path d="M8 9h8m-8 3h5" />',
  check: '<circle cx="12" cy="12" r="9" /><path d="m8 12 3 3 5-6" />',
  clock: '<circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" />',
  flow: '<rect x="3" y="4" width="7" height="6" rx="1" /><rect x="14" y="14" width="7" height="6" rx="1" /><path d="M10 7h4a3 3 0 0 1 3 3v4" />',
  gear: '<path d="M4 7h9m5 0h2M4 17h2m5 0h9" /><circle cx="15.5" cy="7" r="2.5" /><circle cx="8.5" cy="17" r="2.5" />',
  grid: '<rect x="4" y="4" width="7" height="7" rx="1" /><rect x="13" y="4" width="7" height="7" rx="1" /><rect x="4" y="13" width="7" height="7" rx="1" /><rect x="13" y="13" width="7" height="7" rx="1" />',
  inbox: '<path d="M5 5h14l2 9v5H3v-5Z" /><path d="M3 14h5l1.5 2h5L16 14h5" />',
  list: '<path d="M9 6h11M9 12h11M9 18h11M4.5 6v.01M4.5 12v.01M4.5 18v.01" />',
  logout: '<path d="M14 4H5v16h9" /><path d="M10 12h11m-4-4 4 4-4 4" />',
  menu: '<path d="M4 6h16M4 12h16M4 18h16" />',
  pen: '<path d="M4 20h4L19 9l-4-4L4 16Z" /><path d="m13 7 4 4" />',
  plus: '<path d="M12 5v14M5 12h14" />',
  search: '<circle cx="11" cy="11" r="6.5" /><path d="m16 16 4.5 4.5" />',
  spark: '<path d="M11 4c.6 4.5 2.5 6.4 7 7-4.5.6-6.4 2.5-7 7-.6-4.5-2.5-6.4-7-7 4.5-.6 6.4-2.5 7-7Z" /><path d="M19 16v4m-2-2h4" />',
  target: '<circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="4.5" /><path d="M12 12v.01" />',
  ticket: '<path d="M4 6h16v4a2 2 0 0 0 0 4v4H4v-4a2 2 0 0 0 0-4Z" /><path d="M9 10h6m-6 4h4" />',
  unassigned: '<circle cx="10" cy="8" r="4" /><path d="M3 20c0-4 3-6 7-6 1.5 0 2.8.3 3.9.8" /><path d="m16 16 5 5m0-5-5 5" />',
  users: '<circle cx="9" cy="8" r="3.5" /><path d="M2.5 19c0-3.5 2.7-5.5 6.5-5.5s6.5 2 6.5 5.5" /><path d="M16 5a3.5 3.5 0 0 1 0 6.5m2 2.5c2.2.7 3.5 2.5 3.5 5" />',
};

export const icon = (name) => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${ICONS[name]}</svg>`;
