import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { RollPriceField } from '../components/RollPriceField';

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('../i18n/register', () => ({ BUSINESS_NS: 'business' }));

function Form({ initial, weight = 750 }: { initial: number | null; weight?: number }) {
  const [cost, setCost] = useState(initial);
  return (
    <>
      <RollPriceField costPerKg={cost} labelWeight={weight} onChange={setCost} />
      <output>{String(cost)}</output>
    </>
  );
}
const field = () => screen.getByLabelText<HTMLInputElement>(/spools.rollPrice/);
const cost = () => screen.getByRole('status').textContent;

describe('RollPriceField', () => {
  it('turns the price of the roll into a cost per kg', () => {
    render(<Form initial={null} />);
    fireEvent.change(field(), { target: { value: '16,50' } });
    expect(cost()).toBe('22');
    expect(field().value).toBe('16,50'); // as typed, until leaving the field
    fireEvent.blur(field());
    expect(field().value).toBe('16,5');
    fireEvent.change(field(), { target: { value: '' } });
    expect(cost()).toBe('null');
  });

  it('shows the price for the stored cost per kg and ignores what is not a number', () => {
    render(<Form initial={20} />);
    expect(field().value).toBe('15');
    fireEvent.change(field(), { target: { value: '1x' } });
    expect(cost()).toBe('20');
  });

  it('is hidden without a roll weight', () => {
    render(<Form initial={20} weight={0} />);
    expect(screen.queryByLabelText(/spools.rollPrice/)).toBeNull();
  });
});
