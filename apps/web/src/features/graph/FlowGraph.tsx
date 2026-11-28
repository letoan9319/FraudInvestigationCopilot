import { useEffect, useRef } from "react";
import cytoscape from "cytoscape";
import type { Graph } from "../../api/client";

const FONT_STACK = '"Source Sans 3 Variable", "Segoe UI", Arial, sans-serif';

export function FlowGraph({
  graph,
  root,
  activeAccount,
  selected,
  tracePath,
  onSelect,
  onSelectAccount,
}: {
  graph: Graph;
  root: string;
  activeAccount?: string;
  selected?: string;
  tracePath?: string[];
  onSelect?: (id: string) => void;
  onSelectAccount?: (accountId: string) => void;
}) {
  const container = useRef<HTMLDivElement>(null);
  const instance = useRef<cytoscape.Core | null>(null);
  const select = useRef(onSelect);
  const selectAccount = useRef(onSelectAccount);
  select.current = onSelect;
  selectAccount.current = onSelectAccount;

  useEffect(() => {
    if (!container.current) return;
    const cy = cytoscape({
      container: container.current,
      minZoom: 0.18,
      maxZoom: 3,
      wheelSensitivity: 0.22,
      style: [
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
      ],
    });
    instance.current = cy;
    cy.on("tap", "edge", event => {
      const ids = event.target.data("evidence_ids");
      if (Array.isArray(ids) && ids[0]) select.current?.(ids[0]);
    });
    cy.on("tap", "node[kind = 'account']", event => {
      selectAccount.current?.(event.target.id());
    });
    cy.on("mouseover", "edge", () => {
      if (select.current && container.current) container.current.style.cursor = "pointer";
    });
    cy.on("mouseover", "node[kind = 'account']", () => {
      if (selectAccount.current && container.current) container.current.style.cursor = "pointer";
    });
    cy.on("mouseout", "edge, node", () => {
      if (container.current) container.current.style.cursor = "";
    });

    const resize = new ResizeObserver(() => {
      cy.resize();
      if (cy.elements().length > 0) cy.fit(cy.elements(), 36);
    });
    resize.observe(container.current);
    return () => {
      resize.disconnect();
      cy.destroy();
      instance.current = null;
    };
  }, []);

  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    const short = (id: string) => id.replace(/^L[a-f0-9]{12}-/, "");
    const previous = new Map(cy.nodes().map(n => [n.id(), { ...n.position() }] as const));
    cy.elements().remove();
    if (graph.nodes.length === 0) return;

    const validRoot = graph.nodes.some(n => n.id === root) ? root : graph.nodes[0].id;
    const sameRoot = previous.has(validRoot);
    cy.add([
      ...graph.nodes.map(n => ({
        data: { ...n, label: short(n.label) },
        classes: n.id === validRoot ? "root" : "",
      })),
      ...graph.edges.map(e => ({
        data: { ...e, label: short(e.id) },
        classes: graph.highlight_edge_ids.includes(e.id) ? "found" : "",
      })),
    ]);
    cy.layout({
      name: "breadthfirst",
      directed: false,
      roots: [validRoot],
      spacingFactor: 1.45,
      transform: (_node, p) => ({ x: p.y * 1.95, y: p.x * 0.68 }),
      padding: 36,
      fit: false,
      avoidOverlap: true,
    }).run();
    if (sameRoot) {
      cy.nodes().forEach(n => {
        const pos = previous.get(n.id());
        if (pos) n.position(pos);
      });
    }
    cy.fit(cy.elements(), 36);
  }, [graph, root]);

  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    cy.nodes().removeClass("trace-root");
    if (activeAccount && activeAccount !== root) {
      cy.getElementById(activeAccount).addClass("trace-root");
    }
  }, [activeAccount, root, graph]);

  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    cy.edges().removeClass("inspected");
    if (selected) cy.getElementById(selected).addClass("inspected");
  }, [selected, graph]);

  useEffect(() => {
    const cy = instance.current;
    if (!cy) return;
    const pathIds = new Set(tracePath);
    cy.edges().forEach(edge => {
      edge.toggleClass("trace-context", pathIds.size > 0 && !pathIds.has(edge.id()));
    });
  }, [tracePath, graph]);

  function zoom(factor: number) {
    const cy = instance.current;
    if (cy) {
      cy.zoom({
        level: cy.zoom() * factor,
        renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 },
      });
    }
  }

  return (
    <div className="graph-wrap">
      <div className="canvas" ref={container} role="img" aria-label="Sơ đồ dòng tiền và các liên kết theo hồ sơ" />
      <div className="zoom">
        <button type="button" onClick={() => zoom(1.3)} aria-label="Phóng to">+</button>
        <button type="button" onClick={() => zoom(1 / 1.3)} aria-label="Thu nhỏ">−</button>
        <button type="button" onClick={() => instance.current && instance.current.elements().length > 0 && instance.current.fit(undefined, 36)}>Vừa khung</button>
      </div>
    </div>
  );
}
