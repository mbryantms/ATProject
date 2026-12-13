import {
  arrow,
  autoUpdate,
  computePosition,
  flip,
  limitShift,
  offset,
  shift,
  size,
} from '@floating-ui/dom';

// Make Floating UI available globally (optional, for compatibility)
window.FloatingUIDOM = {
  computePosition,
  flip,
  shift,
  offset,
  arrow,
  autoUpdate,
};

// Tooltip functionality
document.addEventListener('DOMContentLoaded', function () {
  // Store active tooltip instances
  const tooltipInstances = new Map();
  let dismissMetadata;

  // Initialize all tooltips
  function initTooltips() {
    const triggers = document.querySelectorAll('[data-tooltip-target]');

    triggers.forEach((trigger) => {
      // Skip if already initialized
      if (tooltipInstances.has(trigger)) return;

      const tooltipId = trigger.dataset.tooltipTarget;
      const tooltip = document.getElementById(tooltipId);

      if (!tooltip) return;

      const config = JSON.parse(trigger.dataset.tooltipConfig || '{}');

      // Create tooltip instance
      const instance = createTooltipInstance(trigger, tooltip, config);
      tooltipInstances.set(trigger, instance);
    });
  }

  function createTooltipInstance(trigger, tooltip, config) {
    let showTimeout, hideTimeout, cleanup;
    const events = new AbortController();
    const { signal } = events;
    const metadata = trigger.closest('#page-metadata');

    const show = () => {
      clearTimeout(hideTimeout);
      clearTimeout(showTimeout);
      if (tooltip.style.display === 'block') return;

      if (config.delay) {
        showTimeout = setTimeout(() => showTooltip(), config.delay);
      } else {
        showTooltip();
      }
    };

    const hide = () => {
      clearTimeout(showTimeout);
      clearTimeout(hideTimeout);
      hideTimeout = setTimeout(() => hideTooltip(), 100);
    };

    const showTooltip = async () => {
      if (metadata) {
        dismissMetadata?.();
        dismissMetadata = hideTooltip;
      }
      tooltip.style.display = 'block';

      // Configure middleware
      const middleware = [
        offset(config.offset || 10),
        flip(),
        shift({ padding: 8, limiter: limitShift({ offset: 4 }) }),
        size({
          padding: 8,
          apply({ availableWidth, elements }) {
            Object.assign(elements.floating.style, {
              maxWidth: Math.min(availableWidth, 360) + 'px', // clamp to viewport
            });
          },
        }),
      ];

      // Add arrow middleware if enabled
      const arrowElement = tooltip.querySelector('[data-popper-arrow]');
      if (config.arrow && arrowElement) {
        middleware.push(arrow({ element: arrowElement }));
      }

      // Compute position
      const { x, y, placement, middlewareData } = await computePosition(
        trigger,
        tooltip,
        {
          placement: config.position || 'top',
          middleware: middleware,
        },
      );

      if (tooltip.style.display !== 'block' || signal.aborted) return;
      // Apply positioning
      Object.assign(tooltip.style, {
        left: `${x}px`,
        top: `${y}px`,
        position: 'absolute',
      });

      // Position arrow if present
      if (config.arrow && arrowElement && middlewareData.arrow) {
        const { x: arrowX, y: arrowY } = middlewareData.arrow;

        Object.assign(arrowElement.style, {
          left: arrowX != null ? `${arrowX}px` : '',
          top: arrowY != null ? `${arrowY}px` : '',
        });
      }

      // Update placement attribute for CSS styling
      tooltip.setAttribute('data-popper-placement', placement);

      // Setup auto-update for dynamic positioning
      cleanup = autoUpdate(trigger, tooltip, async () => {
        const { x, y, placement, middlewareData } = await computePosition(
          trigger,
          tooltip,
          {
            placement: config.position || 'top',
            middleware: middleware,
          },
        );

        Object.assign(tooltip.style, {
          left: `${x}px`,
          top: `${y}px`,
        });

        if (config.arrow && arrowElement && middlewareData.arrow) {
          const { x: arrowX, y: arrowY } = middlewareData.arrow;
          Object.assign(arrowElement.style, {
            left: arrowX != null ? `${arrowX}px` : '',
            top: arrowY != null ? `${arrowY}px` : '',
          });
        }

        tooltip.setAttribute('data-popper-placement', placement);
      });
    };
    const hideTooltip = () => {
      clearTimeout(showTimeout);
      clearTimeout(hideTimeout);
      if (dismissMetadata === hideTooltip) dismissMetadata = null;
      tooltip.style.display = 'none';
      if (cleanup) {
        cleanup();
        cleanup = null;
      }
    };

    // Event listeners based on trigger type
    if (config.trigger === 'hover') {
      trigger.addEventListener('mouseenter', show, { signal });
      trigger.addEventListener('mouseleave', hide, { signal });
      tooltip.addEventListener('mouseenter', () => clearTimeout(hideTimeout), {
        signal,
      });
      tooltip.addEventListener('mouseleave', hide, { signal });

      if (metadata) {
        // Linked metadata keeps its native tab stop and click destination.
        const links = trigger.querySelectorAll('a[href]');
        if (!links.length) trigger.tabIndex = 0;
        for (const target of links.length ? links : [trigger]) {
          target.setAttribute('aria-describedby', tooltip.id);
        }
        trigger.addEventListener('focusin', show, { signal });
        trigger.addEventListener('focusout', hideTooltip, { signal });
        trigger.addEventListener(
          'click',
          (e) => {
            if (e.target.closest('a')) hideTooltip();
          },
          { signal },
        );
      }
    } else if (config.trigger === 'click') {
      trigger.addEventListener('click', (e) => {
        e.preventDefault();
        if (tooltip.style.display === 'block') {
          hide();
        } else {
          show();
        }
      });

      // Close on outside click
      document.addEventListener('click', (e) => {
        if (!trigger.contains(e.target) && !tooltip.contains(e.target)) {
          hide();
        }
      });
    } else if (config.trigger === 'focus') {
      trigger.addEventListener('focus', show);
      trigger.addEventListener('blur', hide);
    }

    return {
      show,
      hide,
      dismiss: hideTooltip,
      destroy: () => {
        events.abort();
        hideTooltip();
      },
    };
  }

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      tooltipInstances.forEach((instance) => instance.dismiss());
    }
  });

  // API for manual tooltip control
  window.Tooltip = {
    init: initTooltips,
    show: (triggerId) => {
      const trigger = document.getElementById(triggerId);
      const instance = tooltipInstances.get(trigger);
      if (instance) instance.show();
    },
    hide: (triggerId) => {
      const trigger = document.getElementById(triggerId);
      const instance = tooltipInstances.get(trigger);
      if (instance) instance.hide();
    },
    destroy: (triggerId) => {
      const trigger = document.getElementById(triggerId);
      const instance = tooltipInstances.get(trigger);
      if (instance) {
        instance.destroy();
        tooltipInstances.delete(trigger);
      }
    },
    destroyAll: () => {
      tooltipInstances.forEach((instance) => instance.destroy());
      tooltipInstances.clear();
    },
  };

  // Initialize tooltips
  initTooltips();

  // Re-initialize when new content is added dynamically
  const observer = new MutationObserver(() => {
    initTooltips();
  });

  observer.observe(document.body, {
    childList: true,
    subtree: true,
  });
});

// Export functions if using as a module elsewhere
export { computePosition, flip, shift, offset, arrow, autoUpdate };
