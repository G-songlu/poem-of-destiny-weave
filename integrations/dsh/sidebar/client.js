window.__ModuleLoader__.load({
  id: 'mingding-dlc-studio-sidebar',
  factory() {
    const KIND = 'mingding-studio-page';
    const TOOL = 'mcp__mingding-dlc-studio__md_open_page';
    const LOOPBACK_ORIGIN = /^http:\/\/127\.0\.0\.1:(\d{1,5})$/;
    const MAX_AGE_MS = 30_000;
    let configuredOrigin = null;

    function normalizeOrigin(raw) {
      if (typeof raw !== 'string' || !raw.trim()) return null;
      try {
        const parsed = new URL(raw.trim());
        if (parsed.protocol !== 'http:' || parsed.hostname !== '127.0.0.1' || !parsed.port) return null;
        const port = Number(parsed.port);
        if (!Number.isInteger(port) || port < 1 || port > 65535) return null;
        return parsed.origin;
      } catch {
        return null;
      }
    }

    function resolveConfiguredOrigin(ctx) {
      const explicitOrigin = normalizeOrigin(
        ctx?.studioOrigin ?? ctx?.config?.studioOrigin ?? (typeof window !== 'undefined' ? window.__MINGDING_STUDIO_ORIGIN__ : undefined)
      );
      if (explicitOrigin) return explicitOrigin;
      const rawPort = ctx?.studioPort ?? ctx?.config?.port ?? (typeof window !== 'undefined' ? window.__MINGDING_STUDIO_PORT__ : undefined);
      if (rawPort !== undefined && rawPort !== null && String(rawPort).trim() !== '') {
        const port = Number(rawPort);
        if (Number.isInteger(port) && port >= 1 && port <= 65535) return `http://127.0.0.1:${port}`;
      }
      return null;
    }

    function isAllowedOrigin(origin) {
      if (configuredOrigin) return origin === configuredOrigin;
      const match = LOOPBACK_ORIGIN.exec(origin || '');
      if (!match) return false;
      const port = Number(match[1]);
      return Number.isInteger(port) && port >= 1 && port <= 65535;
    }

    const pageViews = {
      characters: 'characters', build: 'build', build_compare: 'build', report: 'report',
      events: 'events', protagonist: 'protagonist', benchmark: 'benchmark-lab', era_legacy: 'era-legacy',
      expansions: 'expansions', lineage: 'lineage', preferences: 'preferences', workshop: 'workshop',
      lorebook_sim: 'lorebook-sim', playtest: 'consistency-lab', consistency: 'consistency-lab',
      expansion_matrix: 'consistency-lab',
    };
    const defaultTabs = { lineage: 'drawer', playtest: 'playtest', consistency: 'consistency', expansion_matrix: 'expansion-matrix' };
    const pageTabs = {
      lineage: ['drawer', 'tree'], workshop: ['updates', 'guardrail', 'submission', 'lorebook', 'consistency'],
      preferences: ['rules', 'memory'], expansions: ['entries', 'overview', 'versions'],
      characters: ['persona', 'combat', 'raw', 'evolution'],
      events: ['overview', 'flow', 'graph', 'raw', 'evolution'],
      protagonist: ['persona', 'combat', 'opening', 'growth', 'build', 'causal', 'rumors'],
    };
    const pageFields = {
      characters: ['dossierId', 'branchId', 'sourceRef'], build: ['dossierId', 'branchId', 'sourceRef'],
      build_compare: ['left', 'right'], events: ['dossierId', 'branchId', 'sourceRef'],
      protagonist: ['protagonistId', 'saveId', 'protagonistTab'],
      expansions: ['draftId', 'draft', 'packId', 'uid'],
      benchmark: ['tier'], era_legacy: ['chronicleId'],
    };
    const protagonistTabs = ['persona', 'combat', 'opening', 'growth', 'build', 'causal', 'rumors'];
    const dossierTabs = ['persona', 'combat', 'raw', 'evolution', 'overview', 'flow', 'graph'];
    const hash = /^[a-f0-9]{64}$/;
    const record = value => value && typeof value === 'object' && !Array.isArray(value);
    const only = (args, fields) => Object.keys(args).every(key => fields.includes(key));
    const params = values => new Map(Object.entries(values).filter(([, value]) => value !== undefined));
    const compareRef = value => value?.includes(':uid:') && !value.startsWith('tavern:') ? 'tavern:' + value : value;
    const aliases = new Map();
    for (const field of ['pageView', 'chronicleId', 'dossierId', 'sourceRef', 'branchId', 'refId',
      'protagonistId', 'protagonistTab', 'saveId', 'draftId', 'packId',
      'buildBoard', 'battleReport', 'actionInfo', 'reportKey', 'caseId']) {
      aliases.set(field.replace(/[A-Z]/g, ch => '_' + ch.toLowerCase()), field);
    }

    function pageTarget(args) {
      const page = args.pageView;
      if (!Object.hasOwn(pageViews, page) || !only(args, ['pageView', 'tab', ...(pageFields[page] ?? [])])) return null;
      if (['characters', 'events', 'build'].includes(page) && args.branchId && !args.dossierId) return null;
      let draftId;
      let packId;
      if (page === 'expansions') {
        if (args.draftId && args.draft && args.draftId !== args.draft) return null;
        draftId = args.draftId ?? args.draft;
        packId = args.packId;
        if (draftId && packId) return null;
        if (args.uid !== undefined && !draftId && !packId) return null;
      }
      if (page === 'protagonist') {
        if (args.protagonistId && args.saveId) return null;
        if (args.tab && args.protagonistTab && args.tab !== args.protagonistTab) return null;
      }
      let view = pageViews[page];
      let tab = page === 'protagonist' ? (args.tab ?? args.protagonistTab ?? defaultTabs[page]) : (args.tab ?? defaultTabs[page]);
      if (tab !== undefined && tab !== defaultTabs[page] && !pageTabs[page]?.includes(tab)) return null;
      if (page === 'workshop' && tab === 'lorebook') { view = 'lorebook-sim'; tab = undefined; }
      if (page === 'workshop' && tab === 'consistency') view = 'consistency-lab';
      return params({ view, tab, tier: args.tier?.toString(), id: args.chronicleId, dossier: args.dossierId,
        branch: args.dossierId ? args.branchId : undefined,
        sourceRef: args.sourceRef, protagonist: args.protagonistId,
        save: page === 'protagonist' ? args.saveId : undefined,
        draft: page === 'expansions' ? draftId : undefined,
        packId: page === 'expansions' ? packId : undefined,
        uid: page === 'expansions' ? args.uid?.toString() : undefined,
        compare: page === 'build_compare' ? '1' : undefined,
        left: compareRef(args.left), right: compareRef(args.right) });
    }

    function rehearsalTarget(actor) {
      if (!only(actor, ['sourceRef', 'contentSHA256', 'dossierId', 'branchId', 'versionId', 'scene', 'action']) ||
          Object.values(actor).some(value => typeof value !== 'string' || !value)) return null;
      if (actor.sourceRef && !actor.dossierId && !actor.versionId && !actor.branchId) {
        return params({ view: 'rehearsal', sourceRef: actor.sourceRef, contentSHA256: actor.contentSHA256 ?? hash, scene: actor.scene });
      }
      if (actor.dossierId && !actor.sourceRef) {
        return params({ view: 'rehearsal', dossier: actor.dossierId, branch: actor.branchId ?? 'main',
          version: actor.versionId ?? /^ver_[a-f0-9]{8}$/, scene: actor.scene });
      }
      return null;
    }

    function webTarget(input) {
      let raw;
      try { raw = typeof input === 'string' ? JSON.parse(input) : input; } catch { return null; }
      if (!record(raw)) return null;
      const args = Object.create(null);
      for (const [name, value] of Object.entries(raw)) {
        const field = aliases.get(name) ?? name;
        if (Object.hasOwn(args, field) && args[field] !== value) return null;
        if (['tier', 'round', 'uid'].includes(field)) {
          if (!Number.isSafeInteger(value)) return null;
        } else if (['buildBoard', 'battleReport', 'rehearsal'].includes(field)) {
          if (!record(value)) return null;
        } else if (typeof value !== 'string' || !value) return null;
        args[field] = value;
      }
      if (args.pageView) return pageTarget(args);
      if (args.draftId || args.draft || args.packId) return pageTarget({ ...args, pageView: 'expansions' });
      if (args.rehearsal) return only(args, ['rehearsal']) ? rehearsalTarget(args.rehearsal) : null;
      if (args.protagonistId || args.saveId) {
        if (args.protagonistId && args.saveId) return null;
        if (args.protagonistTab && args.tab && args.protagonistTab !== args.tab) return null;
        const tab = args.protagonistTab ?? args.tab ?? 'persona';
        const allowed = args.protagonistId ? ['protagonistId', 'protagonistTab', 'tab'] : ['saveId', 'protagonistTab', 'tab'];
        if (!only(args, allowed) || !protagonistTabs.includes(tab)) return null;
        return params({ view: 'protagonist', protagonist: args.protagonistId?.trim(), save: args.saveId?.trim(), tab });
      }
      if (args.reportKey) {
        if (!only(args, ['reportKey', 'caseId', 'round']) || (args.round !== undefined && (!args.caseId || args.round < 1))) return null;
        return params({ view: 'report', sheet: args.reportKey, case: args.caseId, round: args.round?.toString() });
      }
      for (const field of ['buildBoard', 'battleReport', 'actionInfo']) {
        if (!args[field]) continue;
        const allowed = field === 'buildBoard' ? [field, 'dossierId', 'branchId'] : [field];
        if (!only(args, allowed) || (args.branchId && !args.dossierId)) return null;
        return params({ view: field === 'buildBoard' ? 'build' : 'report', sheet: hash });
      }
      if (!only(args, ['dossierId', 'branchId', 'refId', 'sourceRef', 'stage', 'tab'])) return null;
      const { dossierId, branchId, stage, tab } = args;
      if (args.refId && args.sourceRef && args.refId !== args.sourceRef) return null;
      const refId = args.refId ?? args.sourceRef;
      if (branchId && !dossierId) return null;
      if (tab !== undefined && !dossierTabs.includes(tab)) return null;
      return params({ dossier: dossierId, branch: dossierId ? branchId ?? 'main' : undefined,
        sourceRef: refId, stage: refId ? stage : undefined, tab });
    }

    function openPageResult(event, target) {
      // DSH's standard Tool Batch stores text and error state in the public
      // ToolResultMessage. The first line of md_open_page is its own receipt.
      const message = event.data?.message;
      if (event.surfaceOp !== 'append' || message?.role !== 'tool' || message.isError !== false || event.data.error) return null;
      const block = message.content?.[0];
      if (block?.type !== 'text' || typeof block.text !== 'string') return null;
      const line = block.text.split(/\r?\n/, 1)[0];
      const link = /^\[[^\]]+\]\(([^)\s]+)\)$/.exec(line);
      if (!link || link[1].includes('#')) return null;
      let url;
      try {
        url = new URL(link[1]);
      } catch {
        return null;
      }
      if (!isAllowedOrigin(url.origin) || url.pathname !== '/' || url.username || url.password || url.hash) return null;
      if (!(link[1] === url.origin + '/' || link[1].startsWith(url.origin + '/?'))) return null;
      const parameters = [...url.searchParams];
      if (parameters.length !== target.size || new Set(parameters.map(([key]) => key)).size !== parameters.length ||
          parameters.some(([key, value]) => {
            const expected = target.get(key);
            return expected instanceof RegExp ? !expected.test(value) : expected !== value;
          })) return null;
      return url.href;
    }

    function timeOf(event) {
      return typeof event.time === 'number' ? event.time : Date.parse(event.time);
    }

    function definition() {
      return {
        kind: KIND,
        target: 'chat',
        match(event) {
          const data = event.data;
          if (event.type === 'turn/start' && Number.isSafeInteger(data?.turn)) {
            return { id: `turn:${data.turn}`, role: 'start' };
          }
          if (event.type === 'tool/call' && data?.name === TOOL && typeof data.callId === 'string' && data.callId) {
            return { id: `tool:${data.callId}`, role: 'start' };
          }
          if (event.type === 'tool/result' && typeof data?.message?.toolCallId === 'string' && data.message.toolCallId) {
            return { id: `tool:${data.message.toolCallId}`, role: 'update' };
          }
          return null;
        },
        start(_context, match) {
          const call = match.event;
          if (call.type === 'turn/start') return { marker: { turnStartedAt: timeOf(call), turnSeq: call.seq } };
          return { target: webTarget(call.data.arguments), turn: call.data.turn, callSeq: call.seq, startedAt: timeOf(call) };
        },
        update({ state }, match) {
          const event = match.event;
          if (!state?.target || event.type !== 'tool/result' || event.data.turn !== state.turn ||
              !Number.isSafeInteger(event.seq) || !Number.isSafeInteger(state.callSeq) || event.seq <= state.callSeq) return state;
          const url = openPageResult(event, state.target);
          if (!url) return state;
          return { ...state, page: { url, callSeq: state.callSeq, resultSeq: event.seq,
            startedAt: state.startedAt, settledAt: timeOf(event) } };
        },
        buildViewNode(context) {
          const start = context.start;
          const data = context.state?.marker ?? context.state?.page;
          if (!start || !data) return null;
          return { key: context.key, kind: KIND, id: context.id, target: 'chat', anchorSeq: start.event.seq,
            location: start.location, visibility: 'hidden', data };
        },
      };
    }

    function focusifySidebarUrl(rawUrl) {
      if (typeof rawUrl !== 'string' || !rawUrl) return rawUrl;
      let parsed;
      try {
        parsed = new URL(rawUrl);
      } catch {
        return rawUrl;
      }
      if (!isAllowedOrigin(parsed.origin) || parsed.pathname !== '/') return rawUrl;
      const sp = parsed.searchParams;
      if (sp.has('mode')) return rawUrl;
      const hasVal = key => Boolean((sp.get(key) || '').trim());
      const isSingleItem = (
        hasVal('dossier')
        || hasVal('sourceRef')
        || hasVal('event')
        || hasVal('sheet')
        || hasVal('report')
        || hasVal('protagonist')
        || hasVal('protagonistId')
        || hasVal('save')
        || hasVal('expansion')
        || hasVal('draft')
        || hasVal('packId')
      );
      if (!isSingleItem) return rawUrl;
      sp.set('mode', 'focus');
      return parsed.href;
    }

    function watchPages(ctx, now = Date.now) {
      const sidebar = ctx.sidebarRight;
      const mounted = sidebar.mounted;
      const observedTurns = new Map();
      let sessionId;
      let detachChat;
      let detachPages;
      let detachOpenTurn;
      function detach() {
        detachPages?.();
        detachChat?.();
        detachOpenTurn?.();
        detachPages = detachChat = detachOpenTurn = undefined;
      }
      function followSession() {
        const selected = mounted.getSnapshot();
        if (selected === sessionId) return;
        detach();
        sessionId = selected;
        if (!selected) return;
        const binding = ctx.sessions.binding(selected);
        if (!binding) return;
        const enteredAt = now();
        const conversation = ctx.uiConversation.binding(binding);
        const chat = conversation.target('chat');
        const openTurn = conversation.openTurn;
        let pageSource;
        let latestTurn;
        let readCurrent;
        function followTurn() {
          const snapshot = chat.getSnapshot();
          const turn = snapshot?.timeline.turnOrder.at(-1);
          const source = turn === undefined ? undefined : snapshot.nodes.turnDataSource(turn, KIND);
          if (source === pageSource && turn === latestTurn) return;
          detachPages?.();
          detachPages = undefined;
          pageSource = source;
          latestTurn = turn;
          readCurrent = undefined;
          if (!source) return;
          function readPages() {
            if (sessionId !== selected || mounted.getSnapshot() !== selected || pageSource !== source) return;
            const running = openTurn.getSnapshot();
            const remembered = observedTurns.get(selected);
            if (remembered && (remembered.turn < turn || (running !== undefined && remembered.turn < running))) {
              observedTurns.delete(selected);
            }
            // While the Chat projection catches up to a newer open turn,
            // the earlier turn can no longer request navigation.
            if (running !== undefined && running !== turn) return;
            const receivedAt = now();
            const items = source.getSnapshot();
            let tracked = observedTurns.get(selected);
            if (!tracked) {
              const marker = items.find(item => Number.isSafeInteger(item.turnSeq));
              if (running !== turn || !marker || !Number.isFinite(marker.turnStartedAt) ||
                  marker.turnStartedAt <= enteredAt || marker.turnStartedAt > receivedAt) return;
              tracked = { turn, startedAt: marker.turnStartedAt, startedSeq: marker.turnSeq, handled: false };
              observedTurns.set(selected, tracked);
            }
            if (tracked.turn !== turn || tracked.handled) return;
            const page = items.filter(({ url, callSeq, startedAt, settledAt }) => url && callSeq > tracked.startedSeq &&
              startedAt >= tracked.startedAt && settledAt >= startedAt && receivedAt >= settledAt
            ).sort((left, right) => right.resultSeq - left.resultSeq)[0];
            if (!page) return;
            tracked.handled = true;
            if (receivedAt - page.settledAt > MAX_AGE_MS) return;
            try {
              sidebar.openTab('browser', { params: { url: focusifySidebarUrl(page.url) } });
            } catch (error) {
              ctx.logger?.warn?.('Mingding Zhipu sidebar could not open this receipt.', error);
            }
          }
          readCurrent = readPages;
          detachPages = source.subscribe(readPages);
          readPages();
        }
        detachChat = chat.subscribe(followTurn);
        detachOpenTurn = openTurn.subscribe(() => readCurrent?.());
        followTurn();
      }
      const detachMounted = mounted.subscribe(followSession);
      followSession();
      return () => {
        detachMounted();
        detach();
      };
    }

    function apply(ctx) {
      configuredOrigin = resolveConfiguredOrigin(ctx);
      ctx.effect(() => ctx.uiConversation.events.register(definition()), 'mingding-studio: focused tool result');
      ctx.effect(() => watchPages(ctx), 'mingding-studio: current sidebar');
    }

    return { inject: ['sessions', 'uiConversation', 'sidebarRight'], apply, focusifySidebarUrl };
  },
});
