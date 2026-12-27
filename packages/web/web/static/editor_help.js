(function () {
  let currentTip = null;
  let pinnedTip = null;
  let hoveredTip = null;
  let closeTimer = null;

  function toggleOf(tip) {
    return tip.querySelector(":scope > summary.help-tip-toggle");
  }

  function bubbleOf(tip) {
    return tip.querySelector(":scope > .help-tip-bubble");
  }

  function pruneDisconnected() {
    if (currentTip && !currentTip.isConnected) currentTip = null;
    if (pinnedTip && !pinnedTip.isConnected) pinnedTip = null;
    if (hoveredTip && !hoveredTip.isConnected) hoveredTip = null;
  }

  function closeTip(tip) {
    if (!tip) return;
    if (tip.open) tip.open = false;
    if (currentTip === tip) currentTip = null;
    if (pinnedTip === tip) pinnedTip = null;
    if (hoveredTip === tip) hoveredTip = null;
  }

  function closeOpenTips(except) {
    document
      .querySelectorAll("details[data-help-tip][open]")
      .forEach(function (tip) {
        if (tip !== except) closeTip(tip);
      });
  }

  function positionBubble(tip) {
    if (!tip || !tip.isConnected) return;
    const bubble = bubbleOf(tip);
    const toggle = toggleOf(tip);
    if (!bubble || !toggle) return;
    const bubbleRect = bubble.getBoundingClientRect();
    const margin = 8;
    const gap = 6;
    const field = tip.closest(".field-with-help");
    const metric = tip.closest(".metric-label");
    const anchorRect = field
      ? field.getBoundingClientRect()
      : metric
        ? metric.getBoundingClientRect()
        : toggle.getBoundingClientRect();
    let left =
      metric && !field ? anchorRect.left : anchorRect.right - bubbleRect.width;
    left = Math.max(
      margin,
      Math.min(left, window.innerWidth - bubbleRect.width - margin)
    );
    const maxTop = Math.max(
      margin,
      window.innerHeight - bubbleRect.height - margin
    );
    let top = anchorRect.bottom + gap;
    if (top + bubbleRect.height > window.innerHeight - margin) {
      const above = anchorRect.top - bubbleRect.height - gap;
      top = above >= margin ? above : maxTop;
    }
    top = Math.max(margin, Math.min(top, maxTop));
    bubble.style.left = Math.round(left) + "px";
    bubble.style.top = Math.round(top) + "px";
  }

  function openTip(tip, pinned = false) {
    if (!tip) return;
    closeOpenTips(tip);
    if (!tip.open) tip.open = true;
    currentTip = tip;
    if (pinned) pinnedTip = tip;
    positionBubble(tip);
  }

  function tipForTarget(target) {
    if (!(target instanceof Element)) return null;
    const direct = target.closest("details[data-help-tip]");
    if (direct) return direct;
    const metric = target.closest(".metric-label");
    return metric ? metric.querySelector("details[data-help-tip]") : null;
  }

  function scheduleClose(tip) {
    if (closeTimer) clearTimeout(closeTimer);
    closeTimer = setTimeout(function () {
      closeTimer = null;
      if (!tip.isConnected || !tip.open) return;
      if (pinnedTip === tip) return;
      if (hoveredTip === tip) return;
      if (tip.contains(document.activeElement)) return;
      closeTip(tip);
    }, 150);
  }

  document.addEventListener("pointerover", function (event) {
    if (event.pointerType === "touch") return;
    pruneDisconnected();
    const tip = tipForTarget(event.target);
    if (!tip) return;
    if (closeTimer) {
      clearTimeout(closeTimer);
      closeTimer = null;
    }
    hoveredTip = tip;
    if (currentTip !== tip || !tip.open) {
      openTip(tip, pinnedTip === tip);
    }
  });

  document.addEventListener("pointerout", function (event) {
    if (event.pointerType === "touch") return;
    const tip = tipForTarget(event.target);
    if (!tip || hoveredTip !== tip) return;
    const next = event.relatedTarget;
    if (next instanceof Element && tipForTarget(next) === tip) return;
    if (next instanceof Node && tip.contains(next)) return;
    hoveredTip = null;
    scheduleClose(tip);
  });

  document.addEventListener("focusin", function (event) {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const tip = target.closest("details[data-help-tip]");
    if (!tip) return;
    if (
      target.matches("summary.help-tip-toggle") &&
      target.matches(":focus-visible")
    ) {
      openTip(tip, pinnedTip === tip);
    } else if (tip.open) {
      currentTip = tip;
      positionBubble(tip);
    }
  });

  document.addEventListener("focusout", function (event) {
    const target = event.target;
    if (!(target instanceof Element)) return;
    const tip = target.closest("details[data-help-tip]");
    if (!tip) return;
    const next = event.relatedTarget;
    if (next instanceof Node && tip.contains(next)) return;
    if (hoveredTip === tip) return;
    if (pinnedTip === tip) return;
    closeTip(tip);
  });

  document.addEventListener("click", function (event) {
    const target = event.target;
    if (!(target instanceof Element)) return;
    pruneDisconnected();
    const summary = target.closest("summary.help-tip-toggle");
    if (summary) {
      event.preventDefault();
      const tip = summary.closest("details[data-help-tip]");
      if (!tip) return;
      if (tip.open && pinnedTip === tip) {
        closeTip(tip);
      } else {
        openTip(tip, true);
      }
      return;
    }
    if (target.closest("details[data-help-tip]")) return;
    closeOpenTips();
  });

  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    pruneDisconnected();
    if (!currentTip) return;
    const tip = currentTip;
    const active = document.activeElement;
    const toggle = toggleOf(tip);
    if (toggle && active && active !== toggle && tip.contains(active)) {
      toggle.focus();
    }
    event.preventDefault();
    closeTip(tip);
  });

  window.addEventListener(
    "scroll",
    function () {
      pruneDisconnected();
      if (currentTip && currentTip.isConnected && currentTip.open) {
        positionBubble(currentTip);
      }
    },
    true
  );

  window.addEventListener("resize", function () {
    pruneDisconnected();
    if (currentTip && currentTip.isConnected && currentTip.open) {
      positionBubble(currentTip);
    }
  });

  document.addEventListener("htmx:afterSwap", pruneDisconnected);
  document.addEventListener("htmx:afterSettle", pruneDisconnected);
})();
