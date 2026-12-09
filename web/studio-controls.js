/* Shared by the browser studio and the embedded reading panel. */
(() => {
  "use strict";
  const escape = value => String(value ?? "").replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const version = text => escape(text).replace(/\bV\d+(?:\.\d+)+(?!\d)/gi,
    number => `<span class="studio-version-badge">${number}</span>`);

  // Shared navigation, reader and combat-tag astrolabe glyphs on a 24-unit grid.
  const glyphs = Object.freeze({
    resourceOther: '<g fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.2 20.8 12 12 20.8 3.2 12Z"/><path d="M12 7.2 16.8 12 12 16.8 7.2 12Z"/><circle cx="12" cy="12" r="1.2" fill="currentColor" stroke="none"/></g>',
    resourceSp: '<g fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M13.2 2.8 6 12.2h5.2l-1.2 9 8-9.8h-5.2Z"/><circle cx="18.2" cy="5.2" r="1.15" fill="currentColor" stroke="none"/></g>',
    resourceMp: '<g fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2.8c2.6 3.9 6.4 7.7 6.4 11.7a6.4 6.4 0 1 1-12.8 0c0-4 3.8-7.8 6.4-11.7Z"/><path d="M9.3 14.6a2.8 2.8 0 0 0 2.7 2.8"/><circle cx="12" cy="11.2" r="1.15" fill="currentColor" stroke="none"/></g>',
    resourceHp: '<g fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20.4 4.8 13.4a4.6 4.6 0 0 1 0-6.6 4.4 4.4 0 0 1 6.3.1L12 7.8l.9-.9a4.4 4.4 0 0 1 6.3-.1 4.6 4.6 0 0 1 0 6.6Z"/><path d="M12 11.2 13.6 13 12 14.8 10.4 13Z" fill="currentColor" stroke="none"/></g>',
    actionSlot: '<path d="M6.5 3.5h11M6.5 20.5h11M8 3.5c0 3.4 1.8 6.3 4 8.5-2.2 2.2-4 5.1-4 8.5M16 3.5c0 3.4-1.8 6.3-4 8.5 2.2 2.2 4 5.1 4 8.5M4 12h2M18 12h2"/><circle cx="12" cy="12" r="1" fill="currentColor" stroke="none"/>',
    attackSlot: '<path d="M12 2.5 14.4 6.2 13.8 16.2h-3.6L9.6 6.2Z"/><path d="M7.5 16.2h9M12 16.2v4.8M3.5 10.5h4.2M16.3 10.5h4.2M6.2 5.2l1.8 1.8M17.8 5.2 16 7"/>',
    close: '<path d="m6 6 12 12M18 6 6 18"/>',
    dossier: '<path d="M4 4h13v15H5a2 2 0 0 1 0-4h12M5 15V4m3 4h6m-6 3h4"/>',
    sheet: '<path d="M4 5h12v9H9l-4 3v-3H4zM9 18h5l4 3v-3h2V9h-2"/>',
    tavern: '<path d="M3 20h18M5 20V9l7-5 7 5v11m-9 0v-5h4v5M3 10l9-7 9 7"/>',
    skill: '<path d="m12 2 2.7 7.3L22 12l-7.3 2.7L12 22l-2.7-7.3L2 12l7.3-2.7zM12 9v6m-3-3h6"/>',
    history: '<path d="M5 4h14M5 20h14M7 4v4l5 4 5-4V4M7 20v-4l5-4 5 4v4"/>',
    feather: '<path d="M3 21 15 9m-9 9 1-7 8-8c5-2 8 1 6 6l-8 8-7 1Zm6-6h5"/>',
    compare: '<path d="M4 7h15m-4-4 4 4-4 4m5 6H5m4-4-4 4 4 4"/>',
    panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16m3-11h6m-6 5h4"/>',
    battle: '<path d="m4 3 3 1 12 13-2 2L4 6zm16 0-3 1-4 5m-3 4-5 5m-2-2 5 5m8-1 4-4"/>',
    book: '<path d="M12 6C9 4 6 4 3 5v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1zm0 0v14"/>',
    branch: '<circle cx="6" cy="5" r="2"/><circle cx="18" cy="6" r="2"/><circle cx="6" cy="19" r="2"/><path d="M6 7v10m12-9c0 5-12 2-12 8"/>',
    spark: '<path d="m10 3 2 6 6 2-6 2-2 7-2-7-6-2 6-2zm9-2 1 3 3 1-3 1-1 3-1-3-3-1 3-1z"/>',
    pencil: '<path d="m4 15-1 6 6-1L21 8l-5-5L4 15Zm9-9 5 5"/>',
    sandbox: '<path d="M9 3h6m-5 0v7l-5 8a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-8V3M8 15h8"/>',
    crest: '<circle cx="12" cy="12" r="9"/><path d="m12 1 2 8 9 3-9 3-2 8-2-8-9-3 9-3zM12 9v6m-3-3h6"/>',
    back: '<path d="M20 12H4m7-7-7 7 7 7"/>',
    forward: '<path d="M4 12h16m-7-7 7 7-7 7"/>',
    external: '<path d="M14 4h6v6m0-6-9 9m7 0v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h6"/>',
    quill: '<path d="M20.2 3.8c-3.9.4-7.8 2.5-10.7 5.5L5.4 13.4l5.2 5.2 4.1-4.1c3-2.9 5.1-6.8 5.5-10.7Z"/><path d="M5.4 13.4 3.5 20.5l7.1-1.9M10.5 11.5l2 2"/>',
    scroll: '<path d="M8 4h10a2 2 0 0 1 2 2v10a4 4 0 0 1-4 4H6a2 2 0 0 1-2-2v-1h10"/><path d="M8 4a2 2 0 0 0-2 2v11"/><path d="M10 9h6M10 13h4"/>',
    compass: '<circle cx="12" cy="12" r="9"/><path d="m16.2 7.8-2.6 6.4-5.8 2 2.6-6.4 5.8-2Z"/>',
    adopt: '<path d="M12 3v11m0 0-4-4m4 4 4-4"/><path d="M5 15v4a1.5 1.5 0 0 0 1.5 1.5h11A1.5 1.5 0 0 0 19 19v-4"/>',
    graph: '<circle cx="5.5" cy="12" r="2.5"/><circle cx="18.5" cy="6.5" r="2.5"/><circle cx="18.5" cy="17.5" r="2.5"/><path d="M7.8 11 16.2 7.5M7.8 13l8.4 3.5"/>',
    download: '<path d="M12 3v11m-4-4 4 4 4-4M3.5 15v5h17v-5"/>',
    copy: '<path d="M8 6V3.5h8L20 7v9h-3"/><path d="M4 7h9l3 3v10.5H4zM12 7v4h4"/>',
    chat: '<path d="M20 11.5a7.5 7.5 0 0 1-11.2 6.5L4 19.5l1.5-4.3A7.5 7.5 0 1 1 20 11.5Z"/><path d="M9 11.5h.01M12 11.5h.01M15 11.5h.01"/>',
    shield: '<path d="M12 3 5 6v5.5c0 4.6 3 8.1 7 9.5 4-1.4 7-4.9 7-9.5V6l-7-3Z"/>',
    sword: '<path d="M20 4h-4L6.8 13.2l4 4L20 8V4Z"/><path d="m5 14 5 5M7.5 16.5 4 20"/>',
    castle: '<path d="M4 20V9h3V5h2v2h2V5h2v2h2V5h2v4h3v11H4Z"/><path d="M10 20v-5a2 2 0 0 1 4 0v5"/>',
    bag: '<path d="M6 8h12l1.2 11a1.5 1.5 0 0 1-1.5 1.6H6.3A1.5 1.5 0 0 1 4.8 19L6 8Z"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>',
    sparkle: '<path d="M12 3c.8 4.4 2.8 6.8 7.5 9-4.7 2.2-6.7 4.6-7.5 9-.8-4.4-2.8-6.8-7.5-9 4.7-2.2 6.7-4.6 7.5-9Z"/>',
    users: '<circle cx="9" cy="8.5" r="3"/><path d="M3.5 19c.6-3.2 2.8-4.8 5.5-4.8s4.9 1.6 5.5 4.8"/><circle cx="16.8" cy="9.5" r="2.3"/><path d="M16.5 14.6c2 .3 3.5 1.6 4 4.4"/>',
    upload: '<path d="M12 16V5m0 0-4 4m4-4 4 4"/><path d="M4 17v2a1.5 1.5 0 0 0 1.5 1.5h13A1.5 1.5 0 0 0 20 19v-2"/>',
    image: '<rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="m21 16-5.2-5.2a1.2 1.2 0 0 0-1.7 0L7 18"/>',
    trash: '<path d="M4 7h16"/><path d="M9.5 7V4.8c0-.4.4-.8.8-.8h3.4c.4 0 .8.4.8.8V7"/><path d="M6.5 7l.9 12.2c.1.7.7 1.3 1.4 1.3h6.4c.7 0 1.3-.6 1.4-1.3L17.5 7"/><path d="M10 11.2v5.5M14 11.2v5.5"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/>',
    holdings: '<path d="M3.5 9h17v10.5l-2 1.5h-13l-2-1.5zM7 9V6.5A3.5 3.5 0 0 1 10.5 3h3A3.5 3.5 0 0 1 17 6.5V9M3.5 10l7 3m10-3-7 3"/><path d="m12 11.5 2 1.2v2.4L12 17l-2-1.9v-2.4z"/>',
    clear: '<path d="m6 6 12 12M18 6 6 18"/>',
    macro: '<path d="M3 19h18M6 16v-5m6 5V7m6 9V4"/><path d="m5 8 6-4 6-1"/>',
    single: '<path d="M12 6v15m0-15C9 3 5 3 3 4v15c3-1 6-1 9 2 3-3 6-3 9-2V4c-2-1-6-1-9 2Z"/>',
    active: '<path d="M12 2.6 14.3 9.7 21.4 12l-7.1 2.3L12 21.4l-2.3-7.1L2.6 12l7.1-2.3Z"/><circle cx="12" cy="12" r="1.35" fill="currentColor" stroke="none"/><path d="M5.4 5.4l1.5 1.5M18.6 5.4l-1.5 1.5M5.4 18.6l1.5-1.5M18.6 18.6l-1.5-1.5"/>',
    extraActive: '<path d="M9 5v12m-6-6h12m4 2v7m-3.5-3.5h7"/>',
    passive: '<path d="M7.2 8.2a3.8 3.8 0 1 0 0 7.6c2.2 0 3.7-2 4.8-3.8 1.1-1.8 2.6-3.8 4.8-3.8a3.8 3.8 0 1 1 0 7.6c-2.2 0-3.7-2-4.8-3.8-1.1-1.8-2.6-3.8-4.8-3.8Z"/><circle cx="7.2" cy="12" r="1" fill="currentColor" stroke="none"/><circle cx="16.8" cy="12" r="1" fill="currentColor" stroke="none"/>',
    weapon: '<path d="M20 4l-4 .8-7.4 7.4 3.2 3.2 7.4-7.4Z"/><path d="M6.8 10.4l6.8 6.8M9.6 14.4l-4.2 4.2M15.8 8.2l-4.2 4.2"/><circle cx="4.5" cy="19.5" r="1.15"/>',
    armor: '<path d="M8.8 3.8a3.2 2.4 0 0 0 6.4 0L20 6.4l-1.4 4.6-2-.6V19.6L12 21l-4.6-1.4v-9.2l-2 .6L4 6.4Z"/><path d="M12 6.6v14M8.6 11.4l3.4 2 3.4-2"/>',
    trinket: '<circle cx="12" cy="15" r="5.4"/><path d="M12 2.8 15.4 6.2 12 9.4 8.6 6.2Z"/><path d="M8.6 6.2h6.8M5.2 4.8l1.2 1M18.8 4.8l-1.2 1"/>',
    consumable: '<path d="M9.2 3.2h5.6M10.2 3.2v4.4L5.6 14a4.8 4.8 0 0 0 3.9 7.5h5a4.8 4.8 0 0 0 3.9-7.5l-4.6-6.4V3.2"/><path d="M6.8 15.6c1.8-.9 3.4.9 5.2 0s3.4.9 5.2 0"/><circle cx="10.5" cy="18.4" r=".95" fill="currentColor" stroke="none"/>',
    material: '<path d="M12 2.6 17.2 7v10L12 21.4 6.8 17V7Z"/><path d="M12 2.6v18.8M6.8 7 12 10.4 17.2 7M6.8 17 12 13.6 17.2 17"/>',
    move: '<path d="M3 8.5h5.2M4.8 15.5h4.2M3.2 12h17.2M15.2 6.8 20.6 12l-5.4 5.2"/>',
    str: '<path d="M4 11V8a2 2 0 0 1 4 0v3-5a2 2 0 0 1 4 0v5-5a2 2 0 0 1 4 0v5-3a2 2 0 0 1 4 0v7l-4 5H9l-5-6Z"/><path d="M4 11h7a2 2 0 0 1 0 4H9"/>',
    agi: '<path d="m4 14 4-2 4-7 4 3-1 5 5 2v4H4v-5ZM4 16h16M6 8H3"/>',
    con: '<path d="M12 3 5 6v5c0 4 3 7 7 10 4-3 7-6 7-10V6Z"/><path d="m9 12 2 2 4-4"/>',
    int: '<path d="M12 7c-3-3-7-2-9-2v13c3 0 6 0 9 2 3-2 6-2 9-2V5c-2 0-6-1-9 2v13Z"/>',
    spi: '<path d="M3 12s3-5.8 9-5.8 9 5.8 9 5.8-3 5.8-9 5.8S3 12 3 12Z"/><path d="M15 12a3 3 0 1 1-6 0"/>',
    distance: '<path d="M3 7.5v9M21 7.5v9M5.2 12h4.2M14.6 12h4.2M7.8 9.2 5 12l2.8 2.8M16.2 9.2 19 12l-2.8 2.8"/><path d="M12 9.6 14.4 12 12 14.4 9.6 12Z"/>',
    targetSingle: '<circle cx="12" cy="12" r="6.8"/><path d="M12 2.4v3.4M12 18.2v3.4M2.4 12h3.4M18.2 12h3.4"/><circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none"/>',
    self: '<circle cx="12" cy="7.6" r="3.2"/><path d="M5.4 20.2a6.6 6.2 0 0 1 13.2 0"/><path d="M7.6 3.6a6.4 6.4 0 0 1 8.8 0"/>',
    point: '<path d="M12 3.2c3.5 0 6.2 2.7 6.2 6.1 0 4.3-4.6 8.3-6.2 10.3-1.6-2-6.2-6-6.2-10.3 0-3.4 2.7-6.1 6.2-6.1Z"/><path d="M7.4 21h9.2"/><circle cx="12" cy="9.4" r="1.9"/>',
    circle: '<circle cx="12" cy="12" r="8.2"/><path d="M12 9.4 14.6 12 12 14.6 9.4 12Z"/>',
    sector: '<path d="M12 20 3.3 9.7a13.5 13.5 0 0 1 17.4 0Z"/><path d="M7.2 14.3a7.5 7.5 0 0 1 9.6 0"/>',
    cone: '<path d="M3.6 12 19.4 5.4a17 17 0 0 1 0 13.2Z"/><path d="M13.2 8a10 10 0 0 1 0 8"/>',
    line: '<path d="M3.2 7.8h17.6M3.2 16.2h17.6M3.6 12h16M16.4 9.4 19.8 12l-3.4 2.6"/>',
    ring: '<circle cx="12" cy="12" r="8.2"/><circle cx="12" cy="12" r="4.3"/><path d="M12 3.8v3.9M12 16.3v3.9"/>',
    area: '<circle cx="12" cy="12" r="8.2" stroke-dasharray="3.2 2.6"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/>',
    red: '<path d="M12 2.6 14.2 8.3 20.1 7.3 16.3 12l3.8 4.7-5.9-1L12 21.4l-2.2-5.7-5.9 1L7.7 12 3.9 7.3l5.9 1Z"/><circle cx="12" cy="12" r="1.1" fill="currentColor" stroke="none"/>',
    teal: '<path d="M9.6 3.6h4.8v6h6v4.8h-6v6H9.6v-6h-6V9.6h6Z"/><circle cx="12" cy="12" r="1.15" fill="currentColor" stroke="none"/>',
    violet: '<path d="M8.4 10.6V7.6a3.6 3.6 0 0 1 7.2 0v3"/><path d="M6.4 10.6h11.2l1.4 1.6v6.8l-1.4 1.6H6.4L5 19v-6.8Z"/><circle cx="12" cy="14.6" r="1.1" fill="currentColor" stroke="none"/><path d="M12 15.6v2.2"/>',
    amber: '<path d="M12 20.4V5.2M6.4 10.6 12 5l5.6 5.6M8.2 15.4 12 11.6l3.8 3.8"/>',
    plum: '<path d="M12 3.6v15.2M6.4 13.4 12 19l5.6-5.6M8.2 8.6 12 12.4l3.8-3.8"/>',
    slate: '<circle cx="12" cy="12" r="5.2"/><circle cx="12" cy="12" r="2"/><path d="M12 3.2v3.6M12 17.2v3.6M3.2 12h3.6M17.2 12h3.6M5.9 5.9l2.4 2.4M15.7 15.7l2.4 2.4M18.1 5.9l-2.4 2.4M8.3 15.7l-2.4 2.4"/>',
    power: '<path d="M14.6 2.6 5.2 12.8h6l-1.8 8.6 9.4-10.2h-6Z"/><path d="M4.2 6.4l2.2 1.6M17.6 16l2.2 1.6"/>',
    evocation: '<path d="M12 2.6c2.6 3 6.6 5.8 6.6 10.6a6.6 6.6 0 1 1-13.2 0c0-2.5 1.1-4.8 2.8-6.4.2 2 1.1 3.3 2.4 3.8-.3-3 .2-5.6 1.4-8Z"/><path d="M12 13.2c1.2 1.1 2 2.2 2 3.5a2 2 0 1 1-4 0c0-1.3.8-2.4 2-3.5Z"/>',
    abjuration: '<path d="M12 2.6 19.6 5.6v5.8c0 4.8-3.2 8.4-7.6 10-4.4-1.6-7.6-5.2-7.6-10V5.6Z"/><path d="M12 6.8 15.4 11.4 12 16 8.6 11.4Z"/><circle cx="12" cy="11.4" r="1" fill="currentColor" stroke="none"/>',
    conjuration: '<circle cx="12" cy="12" r="8.8"/><path d="M12 4.8 18.2 15.6H5.8Z"/><path d="M12 19.2 5.8 8.4h12.4Z"/>',
    divination: '<path d="M2.4 12c2.5-4 5.9-6 9.6-6s7.1 2 9.6 6c-2.5 4-5.9 6-9.6 6s-7.1-2-9.6-6Z"/><circle cx="12" cy="12" r="3.1"/><circle cx="12" cy="12" r="1.1" fill="currentColor" stroke="none"/><path d="M12 3v1.6M7.2 4.2l.8 1.3M16.8 4.2l-.8 1.3"/>',
    enchantment: '<path d="M12 20.6c-3.8-2.6-7.6-5.6-7.6-9.6a4.2 4.2 0 0 1 7.6-2.5 4.2 4.2 0 0 1 7.6 2.5c0 4-3.8 7-7.6 9.6Z"/><path d="M8.8 3.8a5.4 5.4 0 0 1 6.4 0"/><path d="M12 11.4 13.7 13.4 12 15.4 10.3 13.4Z"/>',
    illusion: '<path d="M3 8.4c3.1 1.6 6 .6 9-1.2 3 1.8 5.9 2.8 9 1.2-.5 5.4-2.8 8.6-5.5 8.6-1.8 0-2.8-1.5-3.5-3-.7 1.5-1.7 3-3.5 3C5.8 17 3.5 13.8 3 8.4Z"/><path d="M6.6 11.4c1.2-.9 2.4-.9 3.6 0M13.8 11.4c1.2-.9 2.4-.9 3.6 0"/>',
    necromancy: '<path d="M12 2.8a7.6 7.4 0 0 0-7.6 7.4c0 2.5 1.2 4.4 2.8 5.5l.6 3.5h8.4l.6-3.5c1.6-1.1 2.8-3 2.8-5.5A7.6 7.4 0 0 0 12 2.8Z"/><circle cx="9.2" cy="10.8" r="1.45" fill="currentColor" stroke="none"/><circle cx="14.8" cy="10.8" r="1.45" fill="currentColor" stroke="none"/><path d="M12 13.4v2M10.2 19.2v2M13.8 19.2v2"/>',
    transmutation: '<circle cx="12" cy="12" r="8.8"/><path d="M12 5.2 17.9 15.8H6.1Z"/><path d="M7.6 11.8h8.8"/><circle cx="12" cy="13.6" r="1" fill="currentColor" stroke="none"/>',
    compact: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M4 4h8M4 8h6M4 12h8"/></g>',
    full: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M3 4h10M3 8h10M3 12h10M5 2v4m5 0v4m-4 0v4"/></g>',
    insight: '<g transform="scale(1.5)" stroke-width="1.0333"><circle cx="8" cy="8" r="5.5"/><path d="m10.5 5.5-1.3 3.7-3.7 1.3 1.3-3.7 3.7-1.3Z"/></g>',
    jump: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M4 12 12 4M6 4h6v6"/></g>',
    layout: '<g transform="scale(1.5)" stroke-width="1.0333"><rect x="2.5" y="3" width="11" height="10" rx="1.25"/><path d="M2.5 6.5h11M6.5 6.5V13"/></g>',
    bars: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M3 4.5h9M3 8h6M3 11.5h10"/></g>',
    metrics: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M3 3h4v4H3zM9 3h4v4H9zM3 9h4v4H3zM9 9h4v4H9z"/></g>',
    note: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M4 3h8v10H4zM6 6h4M6 9h4"/></g>',
    summary: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M3 12.5h10M4.5 10V7m3.5 3V4m3.5 6V5.5"/></g>',
    replay: '<g transform="scale(1.5)" stroke-width="1.0333"><circle cx="8" cy="8" r="5.5"/><path d="M6.8 5.7 10.6 8l-3.8 2.3Z"/></g>',
    method: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M3.5 3.5h5a2 2 0 0 1 2 2v7.5h-5a2 2 0 0 0-2 2Zm9 0h-2a2 2 0 0 0-2 2v7.5h4Z"/></g>',
    star: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="m8 2.4 1.6 3.5 3.8.5-2.8 2.6.7 3.8L8 10.9l-3.3 1.9.7-3.8-2.8-2.6 3.8-.5Z"/></g>',
    check: '<path d="m4.5 12.5 4.8 4.8L20 6.7"/>',
    plus: '<path d="M12 4v16M4 12h16"/>',
    reset: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="M4 6.5A4.8 4.8 0 1 1 3.6 10M3.5 3.8v3h3"/></g>',
    up: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="m4 8 4-4 4 4M8 4v8"/></g>',
    down: '<g transform="scale(1.5)" stroke-width="1.0333"><path d="m4 8 4 4 4-4M8 4v8"/></g>',
    event: '<path d="M5 5h10.5L19 8.5V19H5zM15 5v4h4M8 12h8m-8 3h6"/>',
    uncertain: '<path d="M9 9a3 3 0 1 1 4.75 2.4c-1.1.79-1.75 1.28-1.75 2.6m0 3h.01"/>',
    network: '<path d="m7 11 9-5M7 13l9 5M4.5 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5ZM18.5 2.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Zm0 14a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Z"/>',
    fit: '<path d="M4 8V4h4m8 0h4v4M4 16v4h4m8 0h4v-4M9 9h6v6H9z"/>',
    minus: '<path d="M4.5 12h15"/>',
    day: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42m0-14.14-1.42 1.42M6.35 17.65l-1.42 1.42"/>',
    night: '<path d="M20.9 13.35A9 9 0 0 1 10.65 3.1 9 9 0 1 0 20.9 13.35Z"/>',
    refresh: '<path d="M20 9a8 8 0 0 0-14-4L3.5 8M4 15a8 8 0 0 0 14 4l2.5-3M3.5 3v5H9m11.5 13v-5H15"/>',
    save: '<path d="M5 3h13v18l-6.5-4L5 21z"/><circle cx="12" cy="9" r="3"/><path d="m10.5 11.5-.6 2.9 2.1-1 2.1 1-.6-2.9"/>',
    phone: '<rect x="6" y="2" width="12" height="20" rx="3"/><path d="M10 5h4m-3 14h2"/>',
    guide: '<path d="m12 2 3 4 5 1 1 5-3 4-.5 4.5-5.5-1.8-5.5 1.8L6 16l-3-4 1-5 5-1z"/><path d="m12 6 1.3 3.7L17 11l-3.7 1.3L12 16l-1.3-3.7L7 11l3.7-1.3z"/>',
    rehearsal: '<path d="m3 5 11-2 1 7c.3 3-1.6 5.9-4.5 7-3.5-.6-5.5-2.8-6-6zm2.5 3 2-.4m2.3-.4 2-.4m-5 4.9q2.4 1.6 4.4-.8M15 7l6 2-2 7q-1 4.4-5.2 5-2.3-1-3.4-3m4-.7q1.3-1.6 3-.6"/>',
    radar: '<circle cx="11" cy="11" r="8.2"/><circle cx="11" cy="11" r="4.8" stroke-dasharray="18 12"/><path d="m11 11 6-6m.3 12.3 4 4"/><circle cx="9" cy="8.5" r=".7"/>',
    shieldCheck: '<path d="m12 2 8 3.6v5.7c0 4.5-3.2 8.2-8 10.5-4.8-2.3-8-6-8-10.5V5.6Z"/><path d="m8 11.5 2.8 2.8 5.4-6"/>',
    linkCheck: '<path d="m10 14-1.5 1.5a3.9 3.9 0 0 1-5.5-5.5L7 6a4 4 0 0 1 5.5 0M11 12l3-3m-1.5-1 1.8-1.8a3.9 3.9 0 0 1 5.5 5.5L18 13.5m-5 4.1 2.7 2.7 5.6-6"/>',
    package: '<path d="m3.5 7 8.5-4 8.5 4v11L12 22l-8.5-4zM3.5 7l8.5 4 8.5-4M12 11v4m-4-10 8.5 4"/><circle cx="12" cy="17" r="2"/>',
    crown: '<path d="m2.5 8 5 3L12 4l4.5 7 5-3-2.5 10H5zM6 21h12"/><path d="m12 9 .8 2.3 2.2.7-2.2.8L12 15l-.8-2.2L9 12l2.2-.7z"/>',
    benchmark: '<path d="M12 3v17m-6 1h12M3 7l9-2 9 2m-15-.7L2.5 14h7zm12 0L14.5 14h7z"/><path d="M2.5 14q3.5 5 7 0m5 0q3.5 5 7 0"/>',
    alert: '<path d="m12 3 10 17H2zM12 9v5m0 3h.01"/>',
    xCircle: '<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6m0-6-6 6"/>',
    zoom: '<circle cx="10" cy="10" r="6.5"/><path d="m15 15 6 6M7 10h6m-3-3v6"/>',
    eye: '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
    eyeOff: '<path d="m3 3 18 18M9 5.4a11 11 0 0 1 3-.4c7 0 10 7 10 7l-2.1 3.1M5.2 7.2 2 12s3 7 10 7c1.9 0 3.6-.4 5.2-1.2"/>',
    plug: '<path d="M8 2v5m8-5v5M5 7h14v3a7 7 0 0 1-14 0zm7 10v5"/>',
    menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
    motion: '<path d="m12 3 2.3 6.6L21 12l-6.7 2.3L12 21l-2.3-6.7L3 12l6.7-2.4z"/>',
    motionOff: '<circle cx="12" cy="12" r="8" stroke-dasharray="3 3"/>',
    expand: '<path d="M15 4h5v5M9 20H4v-5M20 4l-6 6M4 20l6-6"/>',
    compress: '<path d="M4 14h6v6M20 10h-6V4M10 14l-6 6M14 10l6-6"/>',
    more: '<circle cx="6" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.4" fill="currentColor" stroke="none"/><circle cx="18" cy="12" r="1.4" fill="currentColor" stroke="none"/>',
    globe: '<circle cx="12" cy="12" r="8.5"/><path d="M3.8 12h16.4M12 3.5c2.6 2.3 4 5.2 4 8.5s-1.4 6.2-4 8.5c-2.6-2.3-4-5.2-4-8.5s1.4-6.2 4-8.5Z"/>',
  });
  function iconBody(name) {
    return Object.hasOwn(glyphs, name) ? glyphs[name] : "";
  }
  function icon(name, size = 18, className = "") {
    const width = Number.isFinite(Number(size)) ? Number(size) : 18;
    return `<svg class="studio-icon ${escape(className)}" width="${width}" height="${width}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" focusable="false" aria-hidden="true">${iconBody(name)}</svg>`;
  }
  window.StudioIcons = Object.freeze({ icon, body: iconBody });
  window.StudioPage = Object.freeze({ title(name) { document.title = `${name} · 命定织谱`; } });

  function highlightsRow(items) {
    const list = Array.isArray(items) ? items.map(v => String(v ?? "").trim()).filter(Boolean).slice(0, 6) : [];
    if (!list.length) return "";
    return `<ul class="studio-highlights" aria-label="关键数据">${list.map(item =>
      `<li class="studio-highlight-chip">${escape(item)}</li>`).join("")}</ul>`;
  }

  function richText(value, { entities = [], renderEntity } = {}) {
    const text = String(value ?? "");
    const names = new Map();
    if (entities instanceof Map) {
      for (const [name, render] of entities) if (name) names.set(name, render);
    } else {
      for (const entity of entities) if (entity?.name && !names.has(entity.name)) {
        names.set(entity.name, () => renderEntity ? renderEntity(entity) : escape(entity.name));
      }
    }
    const matches = [];
    for (const [name, render] of names) {
      for (let start = text.indexOf(name); start >= 0; start = text.indexOf(name, start + name.length)) {
        const before = start > 0 ? text[start - 1] : "";
        const after = start + name.length < text.length ? text[start + name.length] : "";
        const quoted = (before === "「" && after === "」") || (before === "『" && after === "』");
        matches.push({
          start: quoted ? start - 1 : start,
          length: quoted ? name.length + 2 : name.length,
          priority: 0,
          render: () => render(name),
        });
      }
    }
    for (const match of text.matchAll(/\bV\d+(?:\.\d+)+(?!\d)/gi)) {
      matches.push({
        start: match.index,
        length: match[0].length,
        priority: 1,
        render: () => `<span class="studio-version-badge">${escape(match[0])}</span>`,
      });
    }
    matches.sort((a, b) => a.start - b.start || a.priority - b.priority || b.length - a.length);
    let end = 0, html = "";
    for (const match of matches) {
      if (match.start < end) continue;
      html += escape(text.slice(end, match.start)) + match.render();
      end = match.start + match.length;
    }
    return html + escape(text.slice(end));
  }

  function detailHistory({ host, scroller, restore }) {
    const stack = [];
    const button = document.createElement("button");
    button.type = "button";
    button.className = "sheet-return";
    button.hidden = true;
    const arrow = document.createElement("span");
    arrow.className = "sheet-return-arrow";
    arrow.setAttribute("aria-hidden", "true");
    arrow.textContent = "←";
    const label = document.createElement("span");
    label.className = "sheet-return-label";
    button.append(arrow, " ", label);
    host?.prepend(button);
    const target = () => typeof scroller === "function" ? scroller() : scroller;
    function paint() {
      if (host && button.parentNode !== host) host.prepend(button);
      button.hidden = !stack.length;
      label.textContent = stack.length ? "返回 " + stack.at(-1).label : "";
    }
    function back() {
      const last = stack.pop();
      if (!last) return;
      restore(last.state);
      paint();
      const element = target();
      if (element) element.scrollTop = last.scroll;
      requestAnimationFrame(() => { if (element?.isConnected) element.scrollTop = last.scroll; });
    }
    button.addEventListener("click", back);
    return { back, paint, clear() { stack.length = 0; paint(); }, push(state, text) {
      if (stack.length === 12) stack.shift();
      stack.push({ state: structuredClone(state), label: text, scroll: target()?.scrollTop || 0 });
      paint();
    } };
  }
  let openMenu;
  let serial = 0;

  function select({ label, value, options, attrs = {} }) {
    const selected = options.find(o => String(o.value) === String(value)) || options[0];
    const data = Object.entries(attrs).filter(([key]) => /^data-[a-z0-9-]+$/.test(key))
      .map(([key, val]) => `${key}="${escape(val)}"`).join(" ");
    return `<button type="button" role="combobox" data-studio-select ${data} value="${escape(selected?.value)}"
      aria-label="${escape(label)}" aria-haspopup="listbox" aria-expanded="false"
      data-options="${escape(JSON.stringify(options))}"><span class="studio-select-label">${version(selected?.label)}</span>
      <i aria-hidden="true" class="studio-chevron"></i></button>`;
  }

  const selectProto = typeof HTMLSelectElement !== "undefined" ? HTMLSelectElement.prototype : null;
  const nativeValueDesc = selectProto ? Object.getOwnPropertyDescriptor(selectProto, "value") : null;
  const nativeIndexDesc = selectProto ? Object.getOwnPropertyDescriptor(selectProto, "selectedIndex") : null;
  const nativeDisabledDesc = selectProto ? Object.getOwnPropertyDescriptor(selectProto, "disabled") : null;

  function readNativeOptions(sel) {
    const rows = [];
    for (const child of sel.children) {
      if (child.tagName === "OPTGROUP") {
        const groupLabel = child.label || "";
        for (const opt of child.children) {
          if (opt.tagName !== "OPTION") continue;
          rows.push({
            value: opt.value,
            label: opt.textContent?.trim() || opt.label || opt.value,
            disabled: Boolean(child.disabled || opt.disabled),
            group: groupLabel,
          });
        }
      } else if (child.tagName === "OPTION") {
        rows.push({
          value: child.value,
          label: child.textContent?.trim() || child.label || child.value,
          disabled: Boolean(child.disabled),
          group: "",
        });
      }
    }
    return rows;
  }

  function syncSelect(sel) {
    const trigger = sel?._studioProxyTrigger;
    if (!trigger) return;
    const rows = readNativeOptions(sel);
    const currentVal = nativeValueDesc ? nativeValueDesc.get.call(sel) : sel.value;
    const chosen = rows.find(o => String(o.value) === String(currentVal)) || rows[0];
    trigger.value = chosen ? String(chosen.value) : "";
    trigger.disabled = Boolean(nativeDisabledDesc ? nativeDisabledDesc.get.call(sel) : sel.disabled);
    const labelSpan = trigger.querySelector(".studio-select-label");
    if (labelSpan) labelSpan.innerHTML = version(chosen?.label || "");
    const ariaLabel = sel.getAttribute("aria-label")
      || sel.closest("label")?.firstChild?.textContent?.trim()
      || sel.closest("label")?.querySelector("span")?.textContent?.trim()
      || trigger.getAttribute("aria-label")
      || "选择";
    trigger.setAttribute("aria-label", ariaLabel);
    if (sel.title) trigger.title = sel.title;
    else trigger.removeAttribute("title");
  }

  function enhanceSelect(sel) {
    if (!sel || sel.tagName !== "SELECT") return null;
    if (sel.multiple || Number(sel.size) > 1 || sel.hasAttribute("data-native-select")) return null;
    if (sel._studioProxyTrigger) {
      if (!sel._studioProxyTrigger.isConnected && sel.parentNode) {
        sel.before(sel._studioProxyTrigger);
      }
      syncSelect(sel);
      return sel._studioProxyTrigger;
    }
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.setAttribute("role", "combobox");
    trigger.setAttribute("data-studio-select", "");
    trigger.setAttribute("data-studio-select-proxy", "");
    trigger.setAttribute("aria-haspopup", "listbox");
    trigger.setAttribute("aria-expanded", "false");
    trigger.innerHTML = '<span class="studio-select-label"></span><i aria-hidden="true" class="studio-chevron"></i>';
    trigger._studioProxySelect = sel;
    sel._studioProxyTrigger = trigger;
    sel.classList.add("studio-native-select-proxy");
    sel.tabIndex = -1;
    sel.setAttribute("aria-hidden", "true");
    sel.before(trigger);

    if (nativeValueDesc && !sel._studioValuePatched) {
      sel._studioValuePatched = true;
      Object.defineProperty(sel, "value", {
        configurable: true,
        get() { return nativeValueDesc.get.call(this); },
        set(v) { nativeValueDesc.set.call(this, v); syncSelect(this); },
      });
      if (nativeIndexDesc) {
        Object.defineProperty(sel, "selectedIndex", {
          configurable: true,
          get() { return nativeIndexDesc.get.call(this); },
          set(v) { nativeIndexDesc.set.call(this, v); syncSelect(this); },
        });
      }
      if (nativeDisabledDesc) {
        Object.defineProperty(sel, "disabled", {
          configurable: true,
          get() { return nativeDisabledDesc.get.call(this); },
          set(v) { nativeDisabledDesc.set.call(this, v); syncSelect(this); },
        });
      }
    }
    sel.addEventListener("change", () => syncSelect(sel));
    const mo = new MutationObserver(() => {
      if (!sel.isConnected) { mo.disconnect(); return; }
      syncSelect(sel);
    });
    mo.observe(sel, { childList: true, subtree: true, attributes: true, attributeFilter: ["disabled", "label", "selected", "aria-label", "title"] });
    syncSelect(sel);
    return trigger;
  }

  function enhanceSelects(root = document) {
    if (!root?.querySelectorAll) return 0;
    let count = 0;
    for (const sel of root.querySelectorAll("select:not([data-native-select])")) {
      if (enhanceSelect(sel)) count += 1;
    }
    return count;
  }

  function setValue(trigger, value) {
    if (trigger._studioProxySelect) {
      const sel = trigger._studioProxySelect;
      if (nativeValueDesc) nativeValueDesc.set.call(sel, String(value));
      else sel.value = String(value);
      syncSelect(sel);
      if (openMenu?.trigger === trigger) close();
      return;
    }
    const option = JSON.parse(trigger.dataset.options).find(row => String(row.value) === String(value));
    if (!option) return;
    trigger.value = String(option.value);
    trigger.querySelector(".studio-select-label").innerHTML = version(option.label);
    if (openMenu?.trigger === trigger) close();
  }

  function close() {
    if (!openMenu) return;
    const { trigger, list } = openMenu;
    openMenu = null;
    trigger.setAttribute("aria-expanded", "false");
    trigger.removeAttribute("aria-controls");
    trigger.removeAttribute("aria-activedescendant");
    list.classList.add("closing");
    list.style.pointerEvents = "none";
    list.setAttribute("aria-hidden", "true");
    setTimeout(() => list.remove(), matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 100);
  }

  function highlight(option) {
    const { list, trigger } = openMenu;
    list.querySelector(".highlight")?.classList.remove("highlight");
    option.classList.add("highlight");
    trigger.setAttribute("aria-activedescendant", option.id);
    const box = option.getBoundingClientRect(), viewport = list.getBoundingClientRect();
    if (box.top < viewport.top) list.scrollTop -= viewport.top - box.top;
    else if (box.bottom > viewport.bottom) list.scrollTop += box.bottom - viewport.bottom;
  }

  function open(trigger) {
    if (trigger.disabled) return;
    close();
    const list = document.createElement("div");
    list.id = `studio-list-${++serial}`;
    list.setAttribute("role", "listbox");
    list.setAttribute("aria-label", trigger.getAttribute("aria-label"));
    list.setAttribute("popover", "manual");
    list.className = "studio-choice-list";
    const options = trigger._studioProxySelect
      ? readNativeOptions(trigger._studioProxySelect)
      : JSON.parse(trigger.dataset.options || "[]");
    const currentValue = trigger._studioProxySelect
      ? String(nativeValueDesc ? nativeValueDesc.get.call(trigger._studioProxySelect) : trigger._studioProxySelect.value)
      : String(trigger.value);
    let lastGroup = "";
    list.innerHTML = options.map((row, i) => {
      const chosen = String(row.value) === currentValue;
      const groupName = String(row.group || "");
      const groupHead = groupName && groupName !== lastGroup
        ? `<div class="studio-choice-group" role="presentation">${escape(groupName)}</div>`
        : "";
      if (groupName) lastGroup = groupName;
      const disabledNote = row.disabled && !trigger._studioProxySelect ? '<small>另一侧</small>' : "";
      return `${groupHead}<div role="option" id="${list.id}-${i}" data-value="${escape(row.value)}"
        aria-selected="${chosen}" aria-disabled="${!!row.disabled}">
        <span>${version(row.label)}</span>${disabledNote || (chosen ? '<b aria-hidden="true">✓</b>' : "")}</div>`;
    }).join("");
    (trigger.closest("dialog") || document.body).append(list);
    list.showPopover?.();
    const rect = trigger.getBoundingClientRect();
    const width = Math.min(innerWidth - 16, Math.max(rect.width, 230));
    list.style.inlineSize = width + "px";
    list.style.left = Math.max(8, Math.min(rect.left, innerWidth - width - 8)) + "px";
    const below = innerHeight - rect.bottom - 12, above = rect.top - 12;
    const up = below < Math.min(list.scrollHeight, 220) && above > below;
    list.style.maxHeight = Math.max(44, Math.min(340, up ? above : below)) + "px";
    list.style.top = (up ? rect.top - list.offsetHeight - 4 : rect.bottom + 4) + "px";
    openMenu = { list, trigger, rect };
    trigger.setAttribute("aria-expanded", "true");
    trigger.setAttribute("aria-controls", list.id);
    const current = list.querySelector('[role="option"][aria-selected="true"]') || list.querySelector('[role="option"]');
    if (current) highlight(current);
  }

  function choose(option) {
    if (!option || option.getAttribute("aria-disabled") === "true") return;
    const trigger = openMenu.trigger;
    const prevValue = trigger._studioProxySelect
      ? String(nativeValueDesc ? nativeValueDesc.get.call(trigger._studioProxySelect) : trigger._studioProxySelect.value)
      : String(trigger.value);
    const changed = prevValue !== option.dataset.value;
    setValue(trigger, option.dataset.value);
    trigger.focus({ preventScroll: true });
    if (changed) {
      if (trigger._studioProxySelect) {
        trigger._studioProxySelect.dispatchEvent(new Event("input", { bubbles: true }));
        trigger._studioProxySelect.dispatchEvent(new Event("change", { bubbles: true }));
      } else {
        trigger.dispatchEvent(new Event("change", { bubbles: true }));
      }
    }
  }

  document.addEventListener("pointerdown", event => {
    if (!openMenu) return;
    if (openMenu.list.contains(event.target)) {
      if (event.target.closest('[role="option"]')) event.preventDefault();
    } else if (!openMenu.trigger.contains(event.target)) close();
  }, true);
  document.addEventListener("click", event => {
    const option = event.target.closest('[role="option"]');
    if (option && openMenu?.list.contains(option)) return choose(option);
    const trigger = event.target.closest("[data-studio-select]");
    if (trigger) openMenu?.trigger === trigger ? close() : open(trigger);
  });
  document.addEventListener("keydown", event => {
    const trigger = event.target.closest("[data-studio-select]");
    if (!trigger) return;
    if (event.key === "Tab") return close();
    const expanded = openMenu?.trigger === trigger;
    if (event.key === "Escape" && !expanded) return;
    if (!["ArrowUp", "ArrowDown", "Home", "End", "Enter", " ", "Escape"].includes(event.key)) return;
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape") return close();
    if (!expanded) return open(trigger);
    const choices = [...openMenu.list.querySelectorAll('[aria-disabled="false"]')];
    if (!choices.length) return;
    const active = openMenu.list.querySelector(".highlight");
    if (event.key === "Enter" || event.key === " ") return choose(active);
    let i = choices.indexOf(active) + (event.key === "ArrowDown" ? 1 : -1);
    if (event.key === "Home") i = 0;
    if (event.key === "End") i = choices.length - 1;
    highlight(choices[(i + choices.length) % choices.length]);
  }, true);
  document.addEventListener("focusin", event => {
    if (openMenu && !openMenu.trigger.contains(event.target) && !openMenu.list.contains(event.target)) close();
  });
  document.addEventListener("scroll", event => {
    if (!openMenu || openMenu.list.contains(event.target)) return;
    const box = openMenu.trigger.getBoundingClientRect();
    if (Math.abs(box.top - openMenu.rect.top) > 1 || Math.abs(box.left - openMenu.rect.left) > 1) close();
  }, true);
  window.addEventListener("resize", close);
  function pageBanner({ eyebrow = "", title = "", subtitle = "", actions = "", titleId = "", extraClass = "", realm = "" } = {}) {
    const cls = ["page-heading", "studio-banner", extraClass].filter(Boolean).join(" ");
    const idAttr = titleId ? ` id="${escape(titleId)}"` : "";
    const realmAttr = realm ? ` data-banner-realm="${escape(realm)}"` : "";
    const hasActions = Boolean(actions && String(actions).trim());
    return `<header class="${cls}"${realmAttr}>
      ${eyebrow ? `<p class="cabinet-eyebrow">${escape(eyebrow)}</p>` : ""}
      <div class="studio-banner-row">
        <h1${idAttr}>${escape(title)}</h1>
        ${hasActions ? `<div class="studio-banner-actions">${actions}</div>` : ""}
      </div>
      ${subtitle ? `<p class="studio-banner-subtitle">${escape(subtitle)}</p>` : ""}
    </header>`;
  }

  const officialEntryNames = {
    5: "世界初始设定", 6: "变量输出规则", 7: "变量更新规则", 8: "公共函数",
    42: "角色生成", 60: "世界规则", 61: "世界主设定", 62: "生命层级与社会阶级",
    89: "种族概览", 95: "诗灵", 124: "英灵", 126: "种族-边境精灵", 137: "势力概览",
    540: "事件信号变量适配", 554: "群山回响-入口",
  };
  const protocolEntryNames = {
    26: "心之壁",
    3430: "角色辅助指导", 516989: "角色辅助指导",
    558408: "品质效果限定", 583937: "品质效果限定",
    704465: "登神长阶", 562969: "登神长阶",
    690172: "核心数值表",
    734401: "技能装备道具生成规则",
    403861: "铭文规则",
    97307: "二维战场坐标开关",
    384950: "战斗协议", 157800: "战斗协议概览", 674861: "战前资源推演", 803940: "状态规则",
  };
  function sourceText(value) {
    return String(value ?? "").replace(
      /(?:(official_worldbook|candlc_framework|canDLC(?:11\.27(?:\.json)?)?|扩展战斗协议|《更复杂与全面的战斗协议》|世界书11\.27(?:\.json)?|官方世界书|世界书|官方|fallback)[\s#：:]*)?`?\buid\s*[=:：]\s*(\d+)\b`?/gi,
      (match, origin, id) => {
        const protocol = /candlc|扩展战斗协议|更复杂与全面的战斗协议/i.test(origin || "") || (!origin || origin === "fallback") && id in protocolEntryNames;
        const book = protocol ? "扩展战斗协议" : "官方世界书";
        const name = (protocol ? protocolEntryNames : officialEntryNames)[id];
        return name ? book + "《" + name + "》" : match;
      }).replace(/官方世界书《世界规则》\s*[《<]虚海规则[》>]/g, "官方世界书《世界规则》（虚海规则）");
  }

  async function copyText(text) {
    const value = String(text ?? "");
    try {
      const clipboard = navigator?.clipboard;
      if (clipboard?.writeText) {
        await clipboard.writeText(value);
        return true;
      }
    } catch {
      // HTTP / 局域网或嵌入式浏览器可能禁用 Clipboard API，降级为离屏 textarea 复制。
    }
    const field = document.createElement("textarea");
    field.value = value;
    field.readOnly = true;
    field.tabIndex = -1;
    field.setAttribute("aria-hidden", "true");
    field.style.cssText = "position:fixed;top:-9999px;left:-9999px;opacity:0;pointer-events:none;";
    const focused = document.activeElement;
    const selection = document.getSelection?.();
    const ranges = Array.from({ length: selection?.rangeCount || 0 }, (_, idx) => selection.getRangeAt(idx));
    document.body.append(field);
    let copied = false;
    try {
      field.focus({ preventScroll: true });
      field.select();
      field.setSelectionRange?.(0, value.length);
      copied = Boolean(document.execCommand?.("copy"));
    } catch {
      copied = false;
    } finally {
      field.remove();
      focused?.focus?.({ preventScroll: true });
      selection?.removeAllRanges?.();
      for (const range of ranges) selection?.addRange?.(range);
    }
    if (!copied) throw new Error("未能写入剪贴板，请手动选中复制。");
    return true;
  }

  function promptButton(label, prompt) {
    return `<button type="button" class="studio-action studio-prompt-button" data-studio-prompt="${escape(prompt)}">${icon("copy", 15)}<span>${escape(label)}</span></button>`;
  }

  function promptCard({ label = "复制委托口令", title = "先和聊天助手聊八分熟", description = "聊定后，助手会把草稿存到这里。回来就能看稿、微调。", prompt }) {
    return `<section class="studio-prompt-card"><div class="studio-prompt-mark">${icon("chat", 23)}</div>
      <div><h3>${escape(title)}</h3><p>${escape(description)}</p>${promptButton(label, prompt)}</div></section>`;
  }

  function installSteps(kind = "worldbook") {
    const steps = kind === "preset"
      ? ["下载主控开局预设（.preset.json）。", "进入《命定之诗》官方自定义开局界面，选择导入预设。", "核对主控与开场内容后开始新档。请勿导入酒馆对话预设。"]
      : ["从导出窗口下载世界书 JSON，记下本次作品名。", "打开酒馆的世界书管理，导入文件并确认出现对应条目。", "把这本世界书挂到目标角色或聊天，核对同名旧版的启停状态后试读。"];
    return `<section class="studio-install-steps"><h3>${icon("download", 17)}${kind === "preset" ? "主控开局预设" : "装回酒馆 3 步指引"}</h3><ol>${steps.map(text => `<li>${escape(text)}</li>`).join("")}</ol></section>`;
  }

  // Delegate once so refreshed panels, embedded readers and new dialogs share copy feedback.
  const promptCopyTimers = new WeakMap();
  document.addEventListener("click", async event => {
    const button = event.target.closest?.("[data-studio-prompt]");
    if (!button) return;
    const label = button.querySelector("span");
    if (!label) return;
    try {
      await copyText(button.dataset.studioPrompt);
      if (!Object.hasOwn(button.dataset, "originalLabel")) {
        button.dataset.originalLabel = label.textContent;
      }
      label.textContent = "已复制";
      const prevTimer = promptCopyTimers.get(button);
      if (prevTimer) window.clearTimeout(prevTimer);
      promptCopyTimers.set(button, window.setTimeout(() => {
        if (label.isConnected && Object.hasOwn(button.dataset, "originalLabel")) {
          label.textContent = button.dataset.originalLabel;
        }
        promptCopyTimers.delete(button);
      }, 2000));
    } catch {
      const dialog = document.createElement("dialog");
      dialog.className = "studio-glass-dialog studio-copy-dialog";
      dialog.setAttribute("aria-label", "手动复制委托口令");
      dialog.innerHTML = `<h2>手动复制委托口令</h2><p>选中下面的口令，使用设备的复制命令。</p><textarea readonly rows="5" aria-label="委托口令"></textarea><form method="dialog"><button class="studio-action">完成</button></form>`;
      dialog.querySelector("textarea").value = button.dataset.studioPrompt;
      document.body.append(dialog);
      dialog.addEventListener("close", () => dialog.remove(), { once: true });
      dialog.showModal();
      dialog.querySelector("textarea").select();
    }
  });
  window.StudioPrompt = Object.freeze({
    button: promptButton, card: promptCard, edit: prompt => promptButton("让助手接着改", prompt),
    newDossier: kind => window.MingdingDrafts.open(kind), installSteps,
  });

  const workshopTools = Object.freeze([
    { key: "lorebook", group: "助手幕后排雷", glyph: "radar", name: "触发与 Token 透视", href: "/?view=lorebook-sim", description: "查看哪些条目会出现，以及它们占用多少上下文。" },
    { key: "consistency", group: "助手幕后排雷", glyph: "linkCheck", name: "全库一致性巡检", href: "/?view=consistency-lab&tab=consistency", description: "找到失效的关联、改名前的旧称与断链引用。" },
    { key: "playtest", group: "助手幕后排雷", glyph: "branch", name: "事件条件核查与分支试跑", href: "/?view=consistency-lab&tab=playtest", description: "用当前存档核对分幕条件，试走事件分支。" },
    { key: "expansion-matrix", group: "助手幕后排雷", glyph: "compare", name: "覆写冲突与变量核查", href: "/?view=consistency-lab&tab=expansion-matrix", description: "对照扩展条目，查找覆写和变量冲突。" },
    { key: "updates", group: "低频手动维护", glyph: "refresh", name: "工坊更新对比", href: "/?view=workshop", description: "对照新版条目，保留自己的改动。" },
    { key: "guardrail", group: "低频手动维护", glyph: "shieldCheck", name: "全库合规体检", href: "/?view=workshop&tab=guardrail", description: "按当前世界书规则检查角色与事件。" },
    { key: "submission", group: "低频手动维护", glyph: "package", name: "工坊投稿打包", href: "/?view=workshop&tab=submission", description: "整理作品说明、预览并导出投稿包。" },
  ]);
  const SELF_UPDATE_STYLE_ID = "studio-self-update-style";
  const selfUpdateState = {
    status: null,
    badgeInitialized: false,
    autoCheckedThisSession: false,
    checking: false,
    applying: false,
    pollTimer: null,
    pollAttempts: 0,
    containers: new Set(),
  };

  function ensureSelfUpdateStyle() {
    if (typeof document === "undefined" || document.getElementById(SELF_UPDATE_STYLE_ID)) return;
    const style = document.createElement("style");
    style.id = SELF_UPDATE_STYLE_ID;
    style.textContent = `
      [data-guide-open] { position: relative; }
      [data-guide-open].has-update-dot::after {
        content: "";
        position: absolute;
        top: 5px;
        right: 5px;
        width: 7px;
        height: 7px;
        border-radius: 999px;
        background: color-mix(in srgb, var(--destiny-gold, #c9a86a) 88%, #fff6e0 12%);
        box-shadow: 0 0 0 1.5px color-mix(in srgb, var(--destiny-surface, #12172a) 88%, transparent);
        pointer-events: none;
      }
      .studio-self-update {
        margin-top: 1.05rem;
        padding-top: .95rem;
        border-top: 1px solid var(--destiny-hairline, rgba(201, 168, 106, .22));
        display: grid;
        gap: .62rem;
      }
      .studio-self-update-head {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: .5rem .8rem;
      }
      .studio-self-update-title {
        display: inline-flex;
        flex-wrap: wrap;
        align-items: center;
        gap: .48rem;
        min-inline-size: 0;
      }
      .studio-self-update-title h3 {
        margin: 0;
        font-family: var(--destiny-serif, serif);
        font-size: 1rem;
        color: var(--destiny-heading, inherit);
        line-height: 1.35;
      }
      .studio-self-update-ver {
        font-size: .82rem;
        color: var(--destiny-muted, inherit);
        letter-spacing: .02em;
      }
      .studio-self-update-new {
        font-size: .78rem;
        color: var(--gold-strong, var(--destiny-gold, #c9a86a));
        padding: .1rem .48rem;
        border-radius: 999px;
        border: 1px solid color-mix(in srgb, var(--destiny-gold, #c9a86a) 45%, transparent);
        background: color-mix(in srgb, var(--destiny-gold, #c9a86a) 11%, transparent);
      }
      .studio-self-update-meta,
      .studio-self-update-msg {
        margin: 0;
        font-size: .84rem;
        line-height: 1.55;
        color: var(--destiny-muted, inherit);
      }
      .studio-self-update-msg[data-tone="warn"] {
        color: var(--gold-strong, var(--destiny-gold, #c9a86a));
      }
      .studio-self-update-notes {
        margin: 0;
        padding: .65rem .82rem;
        border-radius: 8px;
        border: 1px solid var(--destiny-hairline, rgba(201, 168, 106, .22));
        background: color-mix(in srgb, var(--destiny-input, transparent) 78%, transparent);
        font-size: .83rem;
        line-height: 1.6;
        color: var(--destiny-text, inherit);
        white-space: pre-wrap;
        max-block-size: 11rem;
        overflow-y: auto;
      }
      .studio-self-update-actions {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: .55rem;
      }
      .studio-self-update-actions .studio-action {
        min-block-size: 34px;
      }
      .studio-self-update-link {
        display: inline-flex;
        align-items: center;
        gap: .3rem;
        font-size: .83rem;
        color: var(--gold-strong, var(--destiny-gold, #c9a86a));
        text-decoration: none;
        padding: .28rem .42rem;
        border-radius: 6px;
      }
      .studio-self-update-link:hover {
        background: color-mix(in srgb, var(--destiny-gold, #c9a86a) 10%, transparent);
      }
      .studio-self-update-toggle {
        display: inline-flex;
        align-items: center;
        gap: .45rem;
        font-size: .83rem;
        color: var(--destiny-muted, inherit);
        cursor: pointer;
        user-select: none;
      }
      .studio-self-update-toggle input {
        inline-size: 15px;
        block-size: 15px;
        accent-color: var(--destiny-gold, #c9a86a);
        cursor: pointer;
      }
      .studio-self-update-confirm {
        inline-size: min(440px, calc(100% - 2rem));
        padding: 1.25rem 1.35rem;
        border-radius: var(--destiny-radius, 12px);
      }
      .studio-self-update-confirm h3 {
        margin: 0 0 .5rem;
        font-family: var(--destiny-serif, serif);
        font-size: 1.06rem;
        color: var(--destiny-heading, inherit);
      }
      .studio-self-update-confirm p {
        margin: 0 0 .9rem;
        font-size: .86rem;
        line-height: 1.6;
        color: var(--destiny-muted, inherit);
      }
      .studio-self-update-confirm-actions {
        display: flex;
        justify-content: flex-end;
        gap: .55rem;
      }
      .studio-self-update-confirm-actions .studio-action {
        min-block-size: 36px;
      }
    `;
    document.head?.append(style);
  }

  function applyUpdateBadge(hasUpdate) {
    if (typeof document === "undefined") return;
    ensureSelfUpdateStyle();
    const show = Boolean(hasUpdate);
    for (const btn of document.querySelectorAll("[data-guide-open]")) {
      btn.classList.toggle("has-update-dot", show);
      if (show) {
        btn.setAttribute("data-has-update", "true");
      } else {
        btn.removeAttribute("data-has-update");
      }
    }
  }

  async function requestUpdateJson(url, options = {}) {
    const response = await fetch(url, {
      cache: "no-store",
      ...options,
      headers: {
        ...(options.body ? { "Content-Type": "application/json" } : {}),
        ...(options.headers || {}),
      },
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data?.error || data?.message || `请求失败（${response.status}）`);
    }
    return data;
  }

  async function fetchStatus() {
    const data = await requestUpdateJson("/api/studio/self-update/status");
    selfUpdateState.status = data;
    applyUpdateBadge(Boolean(data?.hasUpdate));
    renderAllUpdateContainers();
    return data;
  }

  async function checkNow({ force = true } = {}) {
    if (selfUpdateState.checking) return selfUpdateState.status;
    selfUpdateState.checking = true;
    renderAllUpdateContainers();
    try {
      const data = await requestUpdateJson("/api/studio/self-update/check", {
        method: "POST",
        body: JSON.stringify({ force: Boolean(force) }),
      });
      selfUpdateState.status = { ...(selfUpdateState.status || {}), ...data };
      applyUpdateBadge(Boolean(selfUpdateState.status?.hasUpdate));
      return selfUpdateState.status;
    } catch (err) {
      selfUpdateState.status = {
        ...(selfUpdateState.status || {}),
        offline: true,
        message: err?.message || "检查更新失败，请稍后再试。",
      };
      return selfUpdateState.status;
    } finally {
      selfUpdateState.checking = false;
      renderAllUpdateContainers();
    }
  }

  async function toggleAutoCheck(enabled) {
    try {
      const saved = await requestUpdateJson("/api/studio/self-update/settings", {
        method: "POST",
        body: JSON.stringify({ autoCheckEnabled: Boolean(enabled) }),
      });
      selfUpdateState.status = {
        ...(selfUpdateState.status || {}),
        autoCheckEnabled: Boolean(saved?.autoCheckEnabled),
        message: saved?.autoCheckEnabled ? "已开启每日自动检查更新。" : "已关闭每日自动检查更新，仍可随时手动检查。",
      };
    } catch (err) {
      selfUpdateState.status = {
        ...(selfUpdateState.status || {}),
        message: err?.message || "保存自动检查设置失败。",
      };
    }
    renderAllUpdateContainers();
  }

  function openApplyConfirmDialog(targetVersion) {
    return new Promise(resolve => {
      const dialog = document.createElement("dialog");
      dialog.className = "studio-glass-dialog studio-self-update-confirm";
      dialog.setAttribute("aria-label", "确认更新命定织谱");
      const versionLabel = targetVersion ? ` v${escape(targetVersion)}` : "新版本";
      dialog.innerHTML = `
        <h3>确认升级到${versionLabel}？</h3>
        <p>升级前会自动为当前档案与配置创建回滚备份，仅替换程序文件，不会改动您的数据、配置与导出内容。完成后页面将自动重新载入。</p>
        <div class="studio-self-update-confirm-actions">
          <button type="button" class="studio-action" data-confirm-cancel>暂不更新</button>
          <button type="button" class="studio-action studio-action-primary" data-confirm-ok>立即更新并重启</button>
        </div>
      `;
      let settled = false;
      const finish = confirmed => {
        if (settled) return;
        settled = true;
        if (dialog.open) dialog.close();
        dialog.remove();
        resolve(confirmed);
      };
      dialog.querySelector("[data-confirm-cancel]")?.addEventListener("click", () => finish(false));
      dialog.querySelector("[data-confirm-ok]")?.addEventListener("click", () => finish(true));
      dialog.addEventListener("cancel", event => {
        event.preventDefault();
        finish(false);
      });
      document.body.append(dialog);
      dialog.showModal();
    });
  }

  function stopUpgradePolling() {
    if (selfUpdateState.pollTimer) {
      window.clearTimeout(selfUpdateState.pollTimer);
      selfUpdateState.pollTimer = null;
    }
    selfUpdateState.pollAttempts = 0;
  }

  function startUpgradePolling(previousVersion, targetVersion) {
    stopUpgradePolling();
    const maxAttempts = 45;
    const poll = async () => {
      selfUpdateState.pollAttempts += 1;
      try {
        const latest = await requestUpdateJson("/api/studio/self-update/status");
        selfUpdateState.status = latest;
        const job = latest?.lastJobStatus;
        const upgraded = Boolean(
          (latest?.currentVersion && previousVersion && latest.currentVersion !== previousVersion)
          || (job?.phase === "completed" && (!targetVersion || latest?.currentVersion === targetVersion || job?.currentVersion === targetVersion))
        );
        if (upgraded) {
          selfUpdateState.applying = false;
          stopUpgradePolling();
          applyUpdateBadge(false);
          selfUpdateState.status = {
            ...latest,
            hasUpdate: false,
            message: `已升级到 v${latest.currentVersion || targetVersion}，正在刷新页面……`,
          };
          renderAllUpdateContainers();
          window.setTimeout(() => window.location.reload(), 900);
          return;
        }
        if (job?.phase === "failed") {
          selfUpdateState.applying = false;
          stopUpgradePolling();
          selfUpdateState.status = {
            ...latest,
            message: job.message || "升级未能完成，原有文件已保留。",
          };
          renderAllUpdateContainers();
          return;
        }
        if (job?.message) {
          selfUpdateState.status = { ...latest, message: job.message };
          renderAllUpdateContainers();
        }
      } catch {
        // 服务正在优雅重启期间短暂断开属于正常现象，继续静默等待。
        selfUpdateState.status = {
          ...(selfUpdateState.status || {}),
          message: "服务正在重启并加载新版本，请稍候……",
        };
        renderAllUpdateContainers();
      }
      if (selfUpdateState.pollAttempts >= maxAttempts) {
        selfUpdateState.applying = false;
        stopUpgradePolling();
        selfUpdateState.status = {
          ...(selfUpdateState.status || {}),
          message: "等待重启超时，请手动刷新页面或重新打开命定织谱。",
        };
        renderAllUpdateContainers();
        return;
      }
      selfUpdateState.pollTimer = window.setTimeout(poll, 1600);
    };
    selfUpdateState.pollTimer = window.setTimeout(poll, 1500);
  }

  async function applyNow() {
    const current = selfUpdateState.status || {};
    if (selfUpdateState.applying || !current.hasUpdate) return;
    if (current.installMode === "git_dirty" || current.canAutoApply === false) return;
    const confirmed = await openApplyConfirmDialog(current.latestVersion);
    if (!confirmed) return;

    selfUpdateState.applying = true;
    selfUpdateState.status = {
      ...current,
      message: "正在备份现有档案并准备升级……",
    };
    renderAllUpdateContainers();
    try {
      const resp = await requestUpdateJson("/api/studio/self-update/apply", {
        method: "POST",
        body: JSON.stringify({ confirmed: true }),
      });
      if (resp?.blocked) {
        selfUpdateState.applying = false;
        selfUpdateState.status = {
          ...(selfUpdateState.status || {}),
          installMode: resp.installMode || "git_dirty",
          canAutoApply: false,
          message: resp.message || "检测到本地未提交修改，已自动保护锁定一键升级。",
        };
        renderAllUpdateContainers();
        return;
      }
      if (!resp?.ok) {
        selfUpdateState.applying = false;
        selfUpdateState.status = {
          ...(selfUpdateState.status || {}),
          message: resp?.message || "升级未开始，请稍后再试。",
        };
        renderAllUpdateContainers();
        return;
      }
      if (resp.mode === "git_clean" && resp.completed) {
        selfUpdateState.applying = false;
        applyUpdateBadge(false);
        selfUpdateState.status = {
          ...(selfUpdateState.status || {}),
          currentVersion: resp.currentVersion || current.currentVersion,
          hasUpdate: false,
          message: resp.message || "已拉取新版本并同步宿主技能，重启服务后生效。",
        };
        renderAllUpdateContainers();
        return;
      }
      selfUpdateState.status = {
        ...(selfUpdateState.status || {}),
        message: resp.message || "正在后台下载并替换程序文件，请稍候……",
      };
      renderAllUpdateContainers();
      startUpgradePolling(current.currentVersion, resp.targetVersion || current.latestVersion);
    } catch (err) {
      selfUpdateState.applying = false;
      selfUpdateState.status = {
        ...(selfUpdateState.status || {}),
        message: err?.message || "启动升级失败，原有文件未受影响。",
      };
      renderAllUpdateContainers();
    }
  }

  function isRemoteHost() {
    if (typeof location === "undefined") return false;
    return !["localhost", "127.0.0.1", "[::1]", ""].includes(location.hostname);
  }

  function renderUpdateContainer(container) {
    if (!container || !container.isConnected) return;
    ensureSelfUpdateStyle();
    if (isRemoteHost()) {
      container.innerHTML = `<section class="studio-self-update" aria-label="版本与更新">
        <div class="studio-self-update-head">
          <div class="studio-self-update-title"><h3>版本与更新</h3></div>
        </div>
        <p class="studio-self-update-meta">当前为手机随身阅读连接，版本检查与一键原地升级仅限在电脑端操作。</p>
      </section>`;
      return;
    }
    const st = selfUpdateState.status;
    if (!st) {
      container.innerHTML = `<section class="studio-self-update" aria-label="版本与更新"><p class="studio-self-update-meta">正在读取当前版本信息…</p></section>`;
      return;
    }
    const currentVer = st.currentVersion ? `v${st.currentVersion}` : "v1.0.0";
    const hasUpdate = Boolean(st.hasUpdate && st.latestVersion);
    const isGitDirty = st.installMode === "git_dirty" || st.canAutoApply === false;
    const hosts = Array.isArray(st.detectedHosts) ? st.detectedHosts.filter(h => h?.installed) : [];
    const hostLine = hosts.length ? ` · 升级时自动同步宿主技能：${hosts.map(h => h.label).join(" / ")}` : "";
    const checkedHint = st.checkedAt ? ` · 上次检查：${String(st.checkedAt).slice(0, 10)}` : "";
    const statusTone = (isGitDirty && hasUpdate) || st.offline ? "warn" : "normal";

    container.innerHTML = `
      <section class="studio-self-update" aria-label="版本与更新">
        <div class="studio-self-update-head">
          <div class="studio-self-update-title">
            <h3>版本与更新</h3>
            <span class="studio-self-update-ver">当前 ${escape(currentVer)}</span>
            ${hasUpdate ? `<span class="studio-self-update-new">发现新版 v${escape(st.latestVersion)}</span>` : ""}
          </div>
          <label class="studio-self-update-toggle">
            <input type="checkbox" data-self-update-auto ${st.autoCheckEnabled !== false ? "checked" : ""}>
            <span>自动检查更新（每日最多一次）</span>
          </label>
        </div>
        <p class="studio-self-update-meta">${escape(String(st.installModeReason || "本机独立运行模式").replace(/[。.\s]+$/, ""))}${escape(hostLine)}${escape(checkedHint)}</p>
        ${hasUpdate && st.releaseNotes ? `<div class="studio-self-update-notes">${escape(st.releaseNotes)}</div>` : ""}
        ${st.message ? `<p class="studio-self-update-msg" data-tone="${statusTone}" role="status">${escape(st.message)}</p>` : ""}
        <div class="studio-self-update-actions">
          <button type="button" class="studio-action" data-self-update-check ${selfUpdateState.checking || selfUpdateState.applying ? "disabled" : ""}>
            ${icon("refresh", 15)}<span>${selfUpdateState.checking ? "正在检查…" : "检查更新"}</span>
          </button>
          ${hasUpdate ? `
            <button type="button" class="studio-action studio-action-primary" data-self-update-apply ${isGitDirty || selfUpdateState.applying ? "disabled" : ""}>
              ${icon("download", 15)}<span>${selfUpdateState.applying ? "正在升级…" : "立即更新并重启"}</span>
            </button>
          ` : ""}
          ${hasUpdate && st.releaseUrl ? `
            <a class="studio-self-update-link" href="${escape(st.releaseUrl)}" target="_blank" rel="noopener noreferrer">
              <span>查看新版日志</span>${icon("external", 14)}
            </a>
          ` : ""}
        </div>
      </section>
    `;
  }

  function renderAllUpdateContainers() {
    for (const el of [...selfUpdateState.containers]) {
      if (!el.isConnected) {
        selfUpdateState.containers.delete(el);
        continue;
      }
      renderUpdateContainer(el);
    }
  }

  function bindUpdateContainerEvents(container) {
    if (container.dataset.selfUpdateBound === "true") return;
    container.dataset.selfUpdateBound = "true";
    container.addEventListener("click", event => {
      if (event.target.closest?.("[data-self-update-check]")) {
        checkNow({ force: true });
      } else if (event.target.closest?.("[data-self-update-apply]")) {
        applyNow();
      }
    });
    container.addEventListener("change", event => {
      const box = event.target.closest?.("[data-self-update-auto]");
      if (box) toggleAutoCheck(box.checked);
    });
  }

  function mountGuideUpdate(container) {
    const target = container || document.querySelector("#studio-guide [data-guide-self-update]");
    if (!target) return;
    ensureSelfUpdateStyle();
    selfUpdateState.containers.add(target);
    if (isRemoteHost()) {
      renderUpdateContainer(target);
      return;
    }
    bindUpdateContainerEvents(target);
    renderUpdateContainer(target);
    fetchStatus().catch(() => {});
  }

  function initBadge() {
    if (selfUpdateState.badgeInitialized || typeof window === "undefined") return;
    selfUpdateState.badgeInitialized = true;
    ensureSelfUpdateStyle();
    if (isRemoteHost()) return;
    window.setTimeout(async () => {
      try {
        const status = await fetchStatus();
        if (status?.autoCheckEnabled && status?.cacheStale && !selfUpdateState.autoCheckedThisSession) {
          selfUpdateState.autoCheckedThisSession = true;
          await checkNow({ force: false });
        }
      } catch {
        // 离线或静默状态查询失败时保持零打扰。
      }
    }, 1200);
  }

  window.StudioSelfUpdate = Object.freeze({
    initBadge,
    mountGuideUpdate,
    fetchStatus,
    checkNow,
  });

  window.StudioControls = {
    workshopTools,
    select, setValue, enhanceSelect, enhanceSelects, syncSelect,
    version, richText, highlightsRow, detailHistory, pageBanner, sourceText, copyText,
  };
  if (!window.StudioExtensions) {
    const _views = new Map();
    const _afterRender = [];
    window.StudioExtensions = {
      _views,
      _afterRender,
      registerView(name, mountFn) {
        if (typeof name === "string" && name && typeof mountFn === "function") _views.set(name, mountFn);
      },
      onAfterRender(fn) {
        if (typeof fn === "function") _afterRender.push(fn);
      },
    };
  }
})();
