import { notFound } from 'next/navigation';
import { isDashboardKey } from '@/app/services/dashboard-access';
import TableauxDeBord, {
  metadataTableauxDeBord,
  type ParametresTableauxDeBord,
} from '../components/TableauxDeBord';

// Rendered per request, never at build time: the figures live in the database, and the hour of
// caching is done by the service (unstable_cache).
export const dynamic = 'force-dynamic';

export const metadata = metadataTableauxDeBord;

type Props = {
  params: Promise<{ cle: string }>;
  searchParams: ParametresTableauxDeBord;
};

export default async function Page({ params, searchParams }: Props) {
  // The proxy already answers 404; this keeps the figures out of reach if it is bypassed.
  const { cle } = await params;
  if (!isDashboardKey('base', cle)) {
    notFound();
  }
  return <TableauxDeBord vue="base" searchParams={searchParams} />;
}
