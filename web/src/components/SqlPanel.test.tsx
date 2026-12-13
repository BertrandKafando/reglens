import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { t } from "../i18n";
import { SQL_RESULT } from "../test-fixtures";
import { SqlPanel } from "./SqlPanel";

describe("SqlPanel", () => {
  it("shows generated and executed SQL and the result table", () => {
    render(<SqlPanel sql={SQL_RESULT} s={t("en")} />);
    expect(screen.getByText("Executed")).toBeInTheDocument();
    expect(screen.getByTestId("executed-sql")).toHaveTextContent("LIMIT 100");
    expect(screen.getByText("SQL written by the model")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "exit_plan_status" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "NimbusCloud" })).toBeInTheDocument();
    expect(screen.getByText(/Synthetic data/)).toBeInTheDocument();
  });

  it("explains a rejected query without a table", () => {
    const rejected = {
      ...SQL_RESULT,
      status: "rejected" as const,
      executed_sql: null,
      columns: [],
      rows: [],
      reason: "only SELECT statements are allowed",
    };
    render(<SqlPanel sql={rejected} s={t("fr")} />);
    expect(screen.getByText("Rejetée par le validateur")).toBeInTheDocument();
    expect(screen.getByText(/only SELECT/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByTestId("executed-sql")).toBeNull();
  });
});
