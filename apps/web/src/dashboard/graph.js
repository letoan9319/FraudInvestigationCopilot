import cytoscape from "cytoscape";

const FONT_STACK = '"Source Sans 3 Variable", "Segoe UI", Arial, sans-serif';

const graphStyle = [
  {
    selector: "node",
    style: {
      label: "data(label)",
      width: "label",
      height: "label",
      padding: "10px",
      color: "#163c31",
      "font-family": FONT_STACK,
      "font-size": 13,
      "font-weight": 700,
      "text-valign": "center",
      "text-halign": "center",
      "background-color": "#bcd4c5",
      "border-color": "#54816d",
      "border-width": 2,
    },
  },
  {
    selector: "node[kind = 'device']",
    style: {
      shape: "round-rectangle",
      padding: "9px",
      "background-color": "#efc7a5",
      "border-color": "#aa633e",
    },
  },
  {
    selector: "node[kind = 'ip']",
    style: {
      shape: "diamond",
      padding: "22px",
      "background-color": "#c9cde0",
      "border-color": "#5c6482",
    },
  },
  {
    selector: "node.root",
    style: {
      color: "#ffffff",
      "background-color": "#234d41",
      "border-color": "#aacbbb",
      "border-width": 5,
    },
  },
  {
    selector: "node.trace-root",
    style: {
      color: "#163c31",
      "background-color": "#f6e7d8",
      "border-color": "#b84d32",
      "border-width": 4,
    },
  },
  {
    selector: "edge",
    style: {
      width: 2,
      "curve-style": "bezier",
      "line-color": "#a3ada5",
      "target-arrow-color": "#85968d",
      "target-arrow-shape": "triangle",
      label: "data(label)",
      "font-family": FONT_STACK,
      "font-size": 11,
      color: "#435650",
      "text-background-color": "#f5f6f0",
      "text-background-opacity": 1,
      "text-background-padding": "3px",
    },
  },
  {
    selector: "edge[kind = 'USED_DEVICE'], edge[kind = 'CONNECTED_FROM_IP']",
    style: {
      "line-style": "dashed",
      "line-color": "#b18e69",
      "target-arrow-color": "#b18e69",
    },
  },
  {
    selector: "edge.found",
    style: {
      width: 3,
      "line-color": "#498878",
      "target-arrow-color": "#498878",
    },
  },
  {
    selector: "edge.trace-context",
    style: { opacity: 0.24 },
  },
  {
    selector: "edge.inspected",
    style: {
      opacity: 1,
      width: 5,
      "line-color": "#b84d32",
      "target-arrow-color": "#b84d32",
      color: "#983d24",
      "font-weight": 700,
      "z-index": 10,
    },
  },
      ];

export function createGraph(container, { onEvidence, onAccount }) {
  const cy = cytoscape({
    container,
    minZoom: 0.18,
    maxZoom: 3,
    wheelSensitivity: 0.22,
    style: graphStyle,
  });
  const fit = () => {
    if (cy.elements().length && cy.width() > 0 && cy.height() > 0) cy.fit(undefined, 36);
  };
  const resize = new ResizeObserver(() => {
    cy.resize();
    fit();
  });
  resize.observe(container);

  cy.on("tap", "edge", ({ target }) => {
    const [id] = target.data("evidence_ids");
    if (id) onEvidence(id);
  });
  cy.on("tap", "node[kind = 'account']", ({ target }) => onAccount(target.id()));
  cy.on("mouseover mouseout", "edge, node[kind = 'account']", ({ type }) => {
    container.style.cursor = type === "mouseover" ? "pointer" : "";
  });

  return {
    setGraph(graph, root, mode) {
      const short = id => id.replace(/^L[a-f0-9]{12}-/, "");
      cy.elements().remove();
      if (!graph.nodes.length) return;
      const validRoot = graph.nodes.some(node => node.id === root) ? root : graph.nodes[0].id;
      const highlighted = new Set(graph.highlight_edge_ids);
      cy.add([
        ...graph.nodes.map(node => ({
          data: { ...node, label: short(node.label) },
          classes: node.id === validRoot ? "root" : "",
        })),
        ...graph.edges.map(edge => ({
          data: { ...edge, label: short(edge.id) },
          classes: highlighted.has(edge.id) ? "found" : "",
        })),
      ]);
      const layout = mode === "relations" ? {
        name: "concentric", fit: false, avoidOverlap: true, minNodeSpacing: 34,
        concentric: node => node.id() === validRoot ? 2 : 1,
        levelWidth: () => 1,
      } : {
        name: "breadthfirst", directed: false, roots: [validRoot], spacingFactor: 1.45,
        transform: (_node, p) => ({ x: p.y * 1.95, y: p.x * 0.68 }),
        padding: 36, fit: false, avoidOverlap: true,
      };
      cy.layout(layout).run();
      fit();
    },
    highlight({ selected, tracePath, activeAccount, root }) {
      const path = new Set(tracePath);
      cy.nodes().removeClass("trace-root");
      if (activeAccount && activeAccount !== root) cy.getElementById(activeAccount).addClass("trace-root");
      cy.edges().forEach(edge => {
        edge.toggleClass("inspected", Boolean(selected && edge.data("evidence_ids")?.includes(selected)));
        edge.toggleClass("trace-context", path.size > 0 && !edge.data("evidence_ids")?.some(id => path.has(id)));
      });
      return cy.edges(".inspected").length;
    },
    zoom(factor) {
      cy.zoom({
        level: cy.zoom() * factor,
        renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 },
      });
    },
    fit,
    destroy() {
      resize.disconnect();
      cy.destroy();
    },
  };
}
