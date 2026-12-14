import { Field, Section, Native, Attachments, groups } from './controls';

const copy = document.querySelector('.desk-copy');
const features = [
  ['further_reading', 'Further reading'],
  ['pagefeaturedtag_set', 'Featured tags'],
  ['pagefeaturedcategory_set', 'Featured categories'],
];

export function PagePanel({ id }) {
  if (id === 'presentation') return <Attachments />;
  if (id === 'features')
    return (
      <>
        <p className="st-help">
          Choose related sources and the topics readers can explore from this page.
          Lower numbers appear first.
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
          label="Page URL slug"
        />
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
