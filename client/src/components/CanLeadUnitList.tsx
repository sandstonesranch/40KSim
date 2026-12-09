type LeadableUnit = { id: string; name: string };

type CanLeadUnitListProps = {
  units: LeadableUnit[];
  onSelectUnit: (unitId: string) => void;
};

export default function CanLeadUnitList({ units, onSelectUnit }: CanLeadUnitListProps) {
  return (
    <div className="can-lead-unit-list">
      {units.map(unit => (
        <button
          type="button"
          className="can-lead-unit-card"
          key={unit.id}
          data-unit-id={unit.id}
          aria-label={`View ${unit.name} datasheet`}
          onClick={() => onSelectUnit(unit.id)}
        >
          <span>{unit.name}</span>
          <span className="can-lead-unit-hint">View unit details</span>
        </button>
      ))}
    </div>
  );
}
