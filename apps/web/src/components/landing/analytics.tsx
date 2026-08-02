import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { MetricCard } from "@/components/ui/metric-card";
import { AreaChart } from "@/components/charts/area-chart";
import { BarChart } from "@/components/charts/bar-chart";
import type { ChartConfig } from "@/components/charts/chart-container";
import { Clock3, Mail, MailCheck, CalendarDays, TrendingUp, Wallet } from "@/icons";
import { RevealGroup, RevealItem, Reveal } from "./reveal";
import { SectionHeading } from "./section-heading";

const METRICS = [
  { label: "Open rate", value: "62.1%", change: "+4.2pt", trend: "up" as const, icon: Mail },
  { label: "Reply rate", value: "18.4%", change: "+5.1pt", trend: "up" as const, icon: MailCheck },
  { label: "Meetings booked", value: "128", change: "+32%", trend: "up" as const, icon: CalendarDays },
  { label: "Pipeline value", value: "$482K", change: "+21.7%", trend: "up" as const, icon: Wallet },
  { label: "Avg. response time", value: "3.2h", change: "-38%", trend: "up" as const, icon: Clock3 },
  { label: "Campaign ROI", value: "6.4x", change: "+1.1x", trend: "up" as const, icon: TrendingUp },
];

const pipelineTrend = [
  { month: "Feb", value: 210 },
  { month: "Mar", value: 260 },
  { month: "Apr", value: 305 },
  { month: "May", value: 360 },
  { month: "Jun", value: 420 },
  { month: "Jul", value: 482 },
];
const pipelineConfig: ChartConfig = { value: { label: "Pipeline ($K)", color: "hsl(var(--chart-1))" } };

const campaignPerf = [
  { name: "Outbound", opened: 68, replied: 22 },
  { name: "Re-engage", opened: 54, replied: 16 },
  { name: "Event", opened: 74, replied: 31 },
  { name: "Referral", opened: 81, replied: 38 },
];
const campaignConfig: ChartConfig = {
  opened: { label: "Opened %", color: "hsl(var(--chart-2))" },
  replied: { label: "Replied %", color: "hsl(var(--chart-1))" },
};

export function Analytics(): React.ReactElement {
  return (
    <section className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Analytics"
          title="Full visibility into what's driving pipeline."
          description="Every campaign, sequence, and rep rolls up into one live reporting layer."
        />

        <RevealGroup className="mt-12 grid grid-cols-2 gap-4 lg:grid-cols-3 xl:grid-cols-6">
          {METRICS.map((m) => (
            <RevealItem key={m.label}>
              <MetricCard {...m} className="h-full" />
            </RevealItem>
          ))}
        </RevealGroup>

        <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Reveal delay={0.05}>
            <Card className="h-full">
              <CardHeader>
                <CardTitle>Pipeline value over time</CardTitle>
              </CardHeader>
              <CardContent>
                <AreaChart data={pipelineTrend} config={pipelineConfig} xKey="month" height={260} showLegend={false} />
              </CardContent>
            </Card>
          </Reveal>
          <Reveal delay={0.1}>
            <Card className="h-full">
              <CardHeader>
                <CardTitle>Campaign performance</CardTitle>
              </CardHeader>
              <CardContent>
                <BarChart data={campaignPerf} config={campaignConfig} xKey="name" height={260} />
              </CardContent>
            </Card>
          </Reveal>
        </div>
      </div>
    </section>
  );
}
