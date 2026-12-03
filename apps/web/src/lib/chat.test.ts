import { describe, expect, it } from "vitest";

import { CHAT_SCOPES, joinWithAnd, orderedScopes, scopeSummary } from "./chat";

describe("joinWithAnd", () => {
  it("joins lists the way a sentence would", () => {
    expect(joinWithAnd([])).toBe("");
    expect(joinWithAnd(["Findings"])).toBe("Findings");
    expect(joinWithAnd(["Findings", "Agents"])).toBe("Findings and Agents");
    expect(joinWithAnd(["Findings", "Agents", "Resources"])).toBe("Findings, Agents and Resources");
  });
});

describe("orderedScopes", () => {
  it("keeps the menu's order and drops duplicates and unknown values", () => {
    expect(orderedScopes(["resources", "findings", "weather", "findings"])).toEqual(["findings", "resources"]);
  });
});

describe("scopeSummary", () => {
  it("names the selected topics", () => {
    expect(scopeSummary([])).toBe("Choose topics");
    expect(scopeSummary(["agents", "findings"])).toBe("Findings and Agents");
    expect(scopeSummary(["connectors", "pipelines", "agents"])).toBe("Agents, Pipelines and Connectors");
  });

  it("says Everything when every topic is selected", () => {
    expect(scopeSummary(CHAT_SCOPES.map((s) => s.value))).toBe("Everything");
  });
});
