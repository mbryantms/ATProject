import { Field, Section, Native, Attachments, groups } from './controls';

const copy = document.querySelector('.desk-copy');
const features = [
  ['further_reading', 'Further reading'],
  ['pagefeaturedtag_set', 'Featured tags'],
  ['pagefeaturedcategory_set', 'Featured categories'],
];

export function PagePanel({ id }) {
  const slug = document.getElementById('id_slug');
  const target = { 'home-intro': '/', about: '/about/' }[slug.value];
  if (id === 'presentation') return <Attachments />;
  if (id === 'features')
    return (
      <>
        <p className="st-help">
          Choose related sources. Featured tags and categories appear only on the
          homepage. Lower numbers appear first.
        </p>
        {features.map(
          ([name, title]) =>
            groups.has(name) && (
              <section
                key={name}
                className="st-section st-features"
              >
                <h3>{title}</h3>
                <Native node={groups.get(name)} />
              </section>
            ),
        )}
      </>
    );
  if (id !== 'details') return null;
  return (
    <>
      <Section
        title="Address"
        wide
      >
        <Field
          name="slug"
          label="Page placement"
        />
        <p className="st-help">
          {target ? (
            <>
              Reader destination ·{' '}
              <a
                href={target}
                target="_blank"
                rel="noopener noreferrer"
              >
                {target}
              </a>{' '}
              (saved version)
            </>
          ) : (
            'No reader destination for this slug. Choose home-intro for the homepage or about for /about/. Keep unused pages inactive.'
          )}
        </p>
      </Section>
      <Section title="Reading experience">
        <Field
          name="show_toc"
          label="Table of contents"
        />
        <Field name="first_line_caps" />
        <div className="st-full">
          <Field name="dropcap_style" />
        </div>
      </Section>
      <Section title="Page record">
        <Field name="created_at" />
        <Field name="updated_at" />
      </Section>
    </>
  );
}
export function PageReview({ outcome }) {
  return (
    <aside
      id="studio-review"
      aria-label="Page review"
      tabIndex={-1}
    >
      <Section
        title="Publication"
        wide
      >
        <Field
          name="is_active"
          label="Active page"
          compact
        />
        <p className="st-help">{outcome}</p>
        <div data-checks="" />
        <Native node={copy} />
      </Section>
    </aside>
  );
}
